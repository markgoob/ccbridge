"""Offline tests for ccbridge. Run from the repository root:

    python -m unittest discover -s tests -v

Every test class inherits tests/_safety.SafeTestCase, which keeps the suite
away from the live bridge (C:\\SPB_Data, allegro_sendcmd, Allegro itself).
tests/live_v2.py is the live harness; unittest does not collect it.
"""
