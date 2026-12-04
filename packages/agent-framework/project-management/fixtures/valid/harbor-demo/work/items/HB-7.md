# HB-7 Tide table shows yesterday after midnight

## Acceptance criteria

After 00:00 local time the table shows the new day.

## Write boundary

`site/tides/` and its tests.

## Expected

The table switches to the new day at local midnight.

## Actual

The table keeps yesterday until about 01:00.

## Environment

Site build 0.4.2, Firefox 130 on Windows 11.

## Reproduction

1. Open the tide table at 23:59 local time.
2. Wait two minutes and reload.

## Impact

Visitors read the wrong day's tides for the first hour.

## Severity

S2: visitors see the wrong day for the first hour after midnight.
