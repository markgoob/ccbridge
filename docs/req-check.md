# req_check.py — 送出前的請求守門

每一個要放進 `req.il` 的 SKILL 請求檔，送出前都會先過這支。它擋的是會讓 bridge
卡死、而且從錯誤訊息看不出原因的寫法。**`allegro_eval` 已自動呼叫**（見「接法」），
也可以單獨查一個檔：

```bash
python req_check.py path/to/req.il   # 通過 exit 0，否則 exit 1 並印出行號
```

## 為什麼需要它

`ccBridgeExec` 用 `errset` 保護 `load()`，但有幾類錯誤會逃出去，讓
`ccBridgeBusy` 卡在 `t` 且 `req.il` 被 handle 鎖住，只能靠人工復原。實際踩過或實測確認的：

| 寫法 | SKILL 的解讀 | 後果 |
| --- | --- | --- |
| `(if(a b c))` | 先算 `if`，再把結果當函式呼叫 | 錯誤逃出 errset，bridge 卡死 |
| `'no-form` | `('no - form)`，減法（`-`、`+` 不是符號字元） | 執行時報 `unbound variable - form`，看起來和 `no-form` 無關 |
| `'(no-form yes)`、`quote(no-form)`、`(quote no-form)` | `((no - form) yes)`、`(no - form)`：被 quote 住的資料裡多出一個減法式 | 不報錯，`memq('no\-form …)` 靜默取到 nil |
| 反斜線跳脫少寫一層（例如 \\. 寫成 \. ） | 無效跳脫，解析器降級處理 | regex 語意改變或捕獲失效 |
| 缺 `ccBridgeSeq` | 回應寫成 `seq: unknown` | 呼叫端無法對應 |
| 缺 `ccBridgeRaw` | 回應寫成 `ccBridgeNoResult` | 拿不到結果 |

反過來，無空白的算術是正常寫法：`_la-_lb` 讀成 `(_la - _lb)`，`_la = 5 _lb = 2`
時得 3，所以不檢查（17.4 S024、25.1 S050 headless 實測，2026-12-01）。真的需要帶
`-` 的符號名，寫成 `'no\-form` 或 `stringToSymbol("no-form")`；哨兵值直接用字串
`"no-form"` 最省事。`'` 後面隔著空白、tab 或換行也一樣（`' no-form` 同樣讀成
`('no - form)`），所以這兩條都容許 `'` 後面有空白；但 `'"s" a-b` 的 quote 套在字串上，
後面的 `a-b` 是正常減法，不報。

它同時檢查括號平衡、未結束的字串、以及 BOM（`load()` 會被 BOM 噎到）。字串與
`;` 註解在檢查前會被替換成空白，所以行號仍然對得上原始檔。

## 怎麼判斷「被 quote 住的資料」

`-`、`+` 這條要知道運算子最後是不是落在資料裡，所以 `req_check` 內建一個照實測讀法寫的
小型 SKILL 讀取器：先分詞（符號、數字、字串、註解、續行、跳脫字元），再用一個不遞迴的
迴圈走過括號，記下 `'`、`` ` ``、`,` 各管到哪裡。讀法都在 17.4 S024 與 25.1 S050 headless
實測過，兩版相同；完整清單在 `req_check.py` 讀取器開頭的註解，以及測試 `HyphenReading`。
幾個不直覺的：

- `'`、`` ` ``、`,` 只套在緊接的一個運算元上，但後面用 `->`、`~>`、`.` 串起來的整串都算：
  `'pl -> b(c-d)` 的 `c-d` 是資料，`'(x)->b(c-d)`、`'"s"->b(c-d)` 也是。
- 運算子左邊是數字一樣算：`'(1-a)` 得 `(1 - a)`、`'(x 10k-a)` 得 `(x (10000 - a))`。
  `1e-3` 是一個浮點數，不報。
- 逗號屬於最近一層外圍的反引號；外面沒有反引號的逗號被丟掉。`` `(x ',(n-1)) `` 的
  `(n-1)` 會求值，不報；`',(n-1)` 是資料，照報。
- `#( )` 陣列與 `quote( )`、`(quote …)` 的內容都是資料。
- 名稱緊接 `(` 才是呼叫，中間隔空白、註解或被丟掉的逗號就不是；呼叫、清單、`{ }`
  後面緊接的 `(` 是另一個元素。
- `$`、`%`、`#` 與對不上的 `}` 被讀取器略過，只印一行警告，不會隔開前後：`'(a$-b)`、
  `'(a}-b)` 都得 `(a - b)`，`list('f$(c-d))` 是呼叫。前後有空白就隔開了。

SKILL 讀不進來的寫法（例如名稱中間的 `@`、`'+x`）不另外判斷，照最接近的讀法處理；
請求送出後本來就會在讀取時失敗，不會靜默變形。

## 接法（已接上）

`allegro_eval.evaluate()` 在 `wrap()` 產生請求內容之後、寫入 `req.il` **之前**
呼叫 `req_check.check_text()`。被擋下時丟 `BridgeError`，**`req.il` 不會寫入、
sendcmd 也不會觸發**，訊息連同行號回給呼叫端。走 MCP 的 `allegro_eval` 工具同樣
受這道關卡保護。

錯誤訊息裡的行號是**請求檔**的行號：請求檔第 N 行 = 你的第 N−2 行（wrapper 佔前兩行）。

## API

```python
import req_check
req_check.check_text(text, protocol=True)   # -> 問題清單，空清單代表通過
req_check.check_bytes(raw,  protocol=True)  # 多驗 BOM
req_check.check_file(path,  protocol=True)  # 讀檔 + check_bytes
```

`protocol=False` 用在還沒被 `wrap()` 包起來的裸片段 —— `ccBridgeSeq` / `ccBridgeRaw`
是 wrapper 加的，裸片段不該被要求。

## 已知範圍

只檢查上述可機械判定的形態，不做語意分析。通過不代表請求正確，只代表它不會用
已知的方式弄壞通道。

沒涵蓋的相近陷阱：引數清單裡前面有空白、後面緊貼名稱的 `-` 是一元負號，
`list(_la -_lb)` 得 `(5 -2)`，不是 `(3)`。傳負數本身完全合法，無從區分意圖，所以不擋。
外層沒有 quote 的反引號清單也一樣是資料：逗號只帶走緊接的名稱，`n = 5` 時
`` `(a ,n-1) `` 得 `(a (5 - 1))`，不是 `(a 4)`。但巨集模板本來就會放這種運算式留待求值，
擋了會誤報，所以不擋。包在 `'( )` 裡的反引號清單整段都是資料，照樣檢查
（`'(a `(b c-d))` 靜默存成 `(c - d)`）。

反過來也可能誤判：規則是形態比對，例如 `cond` 子句的第一個元素本身就是函式呼叫
（`cond( (foo(x) ...) )`）會被當成 `(foo(` 誤報。確定是誤判時才繞過：

```bash
python allegro_eval.py --no-check --file my_edit.il
```
