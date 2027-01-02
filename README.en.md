# ccbridge

[繁體中文](README.md) · English (the pages linked from here are in Traditional Chinese)

Let Claude Code run SKILL in the Allegro session you have open and get the results back.

For engineers who design with Allegro PCB Editor or APD and also use Claude Code. Requires Windows, Allegro and Python 3.9 or later. For the other requirements, see [System requirements](#system-requirements). Verified mainly on SPB 17.4.

[System requirements](#system-requirements) · [Installation](#installation) · [Examples](docs/examples.md) · [Security and data](docs/security.md) · [Troubleshooting](docs/troubleshooting.md)

## What it can do

Describe the job in one sentence. These three jobs have actually been done:

- **Check design rules.** Compare the board's line widths, spacings and via sizes with the board manufacturer's process specification, item by item. Of 10 items, 1 did not comply and 2 were marked as not checked.
- **Review the routing on one layer.** Collect statistics on the BOTTOM layer routing, find congested areas and signal traces that are too long, and suggest changes such as moving traces to an inner layer. The suggestions were not verified by actual routing.
- **Create a part footprint.** Create a QFN64 footprint from the datasheet, then read back the coordinates and dimensions of the 65 pins and compare them item by item. All of them matched. This job ran in batch mode without opening the GUI and did not go through the bridge.

For screenshots and full results, see [Examples](docs/examples.md). ccbridge also ships [short notes on 873 `axl*` functions](docs/axl/README.md) and recipes for 44 topics. For all 8 MCP tools, see [Tools and command line](docs/tools.md).

## How it works

![ccbridge diagram: Claude Code calls mcp_server.py over MCP; requests and results pass as files through the IO directory and are executed by ccbridge.il inside Allegro](docs/img/architecture.en.svg)

`mcp_server.py` is an MCP server, the interface Claude Code uses to call external tools. Requests and results are exchanged as files, and no network port is opened. For the order of each step, see [How it works](docs/how-it-works.md).

## Five things to know before you use it

1. **Any account that can write to the IO directory or `pcbenv` can run code in your Allegro.** The IO directory holds requests and results. By default it is under your user folder. `pcbenv` is Allegro's SKILL load path, commonly `C:\SPB_Data\pcbenv`, and its permissions are often looser. Check both during installation. See [Security and data](docs/security.md).
2. **`allegro_eval` changes the open board directly, with no confirmation step.** Ask Claude to wrap writes in a transaction so you can roll back if something goes wrong. For important boards, back up first or use a copy.
3. **When two Allegro sessions are open, only one of them executes requests, and its open board is not necessarily the one you want to change.** For writes, ask Claude to use `allegro_eval` and specify `design`. If the open design does not match, nothing is executed. If there are boards with the same name, give the full path. Do not use `allegro_command` in this situation, because it does not do this check. See [Two Allegro sessions open at once](docs/deploy.md#同時開兩個-allegro).
4. **After a write request times out, do not rush to resend it.** `CLAIMED, NO REPLY` or `UNKNOWN` means it may already have been executed. Read the board back first to confirm. See [On a timeout, read the first line](docs/troubleshooting.md#逾時的時候看第一行).
5. **Design data is sent to the AI model.** Tool replies include the design content you query, and the manual lookup tools also send Cadence's help text. If you have confidentiality requirements, read [What is sent to the model](docs/security.md#哪些內容會送進模型) first.

## System requirements

### Required software

| Item | Requirement |
|---|---|
| Operating system | Windows. Tested on Windows 11. Other versions have not been tested |
| Allegro | Allegro PCB Editor or APD with a working license. Verified mainly on SPB 17.4. For other versions, see [What has been verified](#what-has-been-verified) |
| Python | Python 3.9 or later for Windows. Tested with 3.13. The `python` command must work from the command line. If it does not, set `command` in installation step 2 to the full path of `python.exe`. Only the standard library is used, so there are no packages to install |
| Claude Code | Installed directly on Windows, not inside WSL. For account, network and hardware requirements, see the [official page](https://code.claude.com/docs/en/setup) |
| Git | Used to download and update this repo |

### Environment

- **Allegro and Claude Code run on the same PC under the same Windows account.** They communicate through files in the IO directory. Its path comes from the user folder and the computer name, so if either differs, they cannot connect.
- **Your user folder is on a drive with a letter, such as `C:`.** A network path such as `\\server\...` does not work.
- **No other account can write to your user folder**, except SYSTEM and administrators. Step 1 of [Installation](#installation) shows how to check.
- **Cadence is installed under `C:\Cadence`.** If it is somewhere else, set the environment variable `CDSROOT` to the folder that directly contains `tools` and `share`, not its parent folder. Without it, `allegro_doc` cannot find the manuals. Reading and writing boards is not affected.

### Extra requirements for optional features

| Feature | Requirement |
|---|---|
| [Qt forms](docs/qtform.md) | Python 3.10 or later and PySide6 |
| [Batch runs without the GUI](docs/headless.md) | The scripts on that page use PowerShell 5.1, which is built into Windows |
| [Automatic handling of startup dialogs](docs/dialog-watch.md) | PowerShell 5.1, which is built into Windows, and Windows OCR for English or for your Windows language |
| Offline tests in `tests/` | Python 3.12 or later |

## Installation

This is the shortest path. For details, see the [full installation guide](docs/install.md). To upgrade from an old version whose IO directory is still at `C:\SPB_Data\ccbridge`, see [Upgrading from the old IO directory](docs/deploy.md#從舊的-io-目錄升級).

![File locations after installation: .mcp.json in the project folder, ccbridge.il and allegro.ilinit in pcbenv, enable in the IO directory](docs/img/setup.en.svg)

### 1. Deploy the SKILL side

First, using the account that runs Allegro, check the permissions on two folders:

```powershell
icacls $env:USERPROFILE
icacls C:\SPB_Data\pcbenv
```

For the user folder, the only entries with `(F)`, `(M)` or `(W)` should be yourself, `NT AUTHORITY\SYSTEM` and `BUILTIN\Administrators`. If there are any other accounts or groups, do not continue. Ask your system administrator to deal with it first.

If other accounts can write to `pcbenv`, they can already run code in your Allegro, even without ccbridge. We recommend asking your system administrator to tighten it as well.

Next, clone the repo under your own user folder. Any account that can change these files can run code as you, and by default other accounts on the same PC can modify a new folder created at the root of a drive. Keep this folder, because the MCP server runs from it:

```bash
git clone https://github.com/markgoob/allegro-pcb-ccbridge.git
```

Copy `skill/ccbridge.il` from it to `C:\SPB_Data\pcbenv\`, then make Allegro load it at startup.

> **Look at the startup file before you change it.** The procedure is different if you use APD and `pcbenv` contains `apd.ilinit`, or if the startup file contains Chinese comments. In either case, read step 1 of the [full installation guide](docs/install.md) first.

If `pcbenv` already contains `allegro.ilinit`, first copy it unchanged to `allegro.ilinit.pre-ccbridge` as a backup, then add the line below. If it does not, create it as a plain text file that contains only this line:

```skill
load("ccbridge.il")
```

### 2. Register the MCP server

Create `.mcp.json` in your project folder. If you already have one, add only the `allegro` section to `mcpServers`. Replace `<repo>` with the location of your clone. Use forward slashes, for example `<your user folder>/mcp/allegro-pcb-ccbridge/mcp_server.py`. If you use backslashes, double each one:

```json
{
  "mcpServers": {
    "allegro": {
      "command": "python",
      "args": ["<repo>/mcp_server.py"]
    }
  }
}
```

### 3. Let Allegro start accepting requests

Create an empty file named `enable` in the IO directory. From then on, `ccbridge.il` starts polling automatically each time it is loaded:

```powershell
New-Item -ItemType File -Force "$env:USERPROFILE\.ccbridge\$env:COMPUTERNAME\enable"
```

⚠ Do not put `enable` in a directory that syncs automatically to other machines. If your user folder syncs, read [Security and data](docs/security.md) first. To stop automatic polling, delete `enable` and restart Allegro.

### 4. Confirm the connection

Restart Allegro, then restart Claude Code from the folder that contains `.mcp.json`. If it asks whether to use the MCP server `allegro`, agree. Then tell Claude "Use allegro_status to check the connection". You should see `bridge: responding`, with `poller armed` on the same line. If not, see [Troubleshooting](docs/troubleshooting.md).

For your first try, we recommend opening a copy of a board and telling Claude "Only read the current design and tell me the board name and the number of nets. Do not change anything." On 17.4, the net count read from a copy of the `demo.brd` that ships with Cadence was 53.

## More uses

- **Batch runs without the GUI, automatic handling of startup dialogs, and Qt forms.** None of the three [companion tools](docs/companion-tools.md) depends on the bridge, and you can use each one on its own.
- **A board taken all the way to manufacturing files.** The [ESP32-PICO-D4 two-layer board](docs/esp32.md) goes from a netlist to manufacturing files that can be handed to JLCPCB for production, followed by trace impedance and IR drop simulations. The Allegro steps ran in batch mode on 17.2 and did not go through the bridge. The RF and USB impedances did not meet their targets. That page gives the reasons.

## What has been verified

- The read and write channel has been verified on SPB 17.4, both headless and in a session with the GUI open.
- 25.1 has only been confirmed headless: it loads and responded to one request.
- 17.2 has not been retested with the changes for the user folder, the single owner and `design`. On 23.1, only the old version v1 has been verified.

For the environments in which each component has been verified, see [Verification scope](docs/verification.md).

## Documentation

| What you want to do | Which page to read |
|---|---|
| Install and check your environment | [Installation](docs/install.md) · [Security and data](docs/security.md) · [Verification scope](docs/verification.md) |
| Start using it | [Tools and command line](docs/tools.md) · [axl function reference](docs/axl/README.md) · [Examples](docs/examples.md) · [Limitations](docs/limits.md) · [ESP32 example board](docs/esp32.md) |
| Fix problems and upgrade | [Troubleshooting](docs/troubleshooting.md) · [Deployment, upgrades and multiple Allegro sessions](docs/deploy.md) |
| Use the companion tools | [Overview](docs/companion-tools.md) · [Batch runs without the GUI](docs/headless.md) · [Startup dialogs](docs/dialog-watch.md) · [Qt forms](docs/qtform.md) |
| Understand how it works | [How it works](docs/how-it-works.md) · [Protocol v2](docs/bridge-v2.md) · [Request checks](docs/req-check.md) · [Knowledge sources](docs/knowledge.md) · [Why not use `ipc*`](docs/why-not-ipc.md) · [File list](docs/files.md) |

## License

This project is licensed under the Apache License 2.0. For the full text, see [LICENSE](LICENSE). See also [NOTICE](NOTICE).

Cadence, Allegro, OrCAD, Sigrity, PowerDC, SPEED2000, Claude, Claude Code, Qt, Silicon Labs and EFM32 are trademarks or registered trademarks of their respective owners. Other product names in the text may be as well. This project is not affiliated with, sponsored by or endorsed by Cadence or Anthropic.

Some images in `docs/img` show screens of Cadence software or design data read through it, or were made from the output of Cadence software. For the file-by-file list, see [NOTICE](NOTICE). The content in them that belongs to Cadence is used for illustration only and is not covered by the Apache License 2.0. The same applies to Cadence message text quoted in the tests and documentation.
