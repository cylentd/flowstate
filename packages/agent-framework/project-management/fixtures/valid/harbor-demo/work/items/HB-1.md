# HB-1 Set up the tide data import

## Acceptance criteria

The importer loads a week of tide readings from the harbor office CSV.

## Write boundary

`import/` and its tests.

## Evidence

Test output is stored in work/evidence/hb-1-import.txt.

## Status of the harbor import

A heading that only starts with a field name is allowed. Inline code such as `<!--` is not a comment.

## Notes

The board refuses live fields in a detail file. A fenced example is not a live field:

```text
Status: Done
- [ ] HB-5 pretend task list
```
