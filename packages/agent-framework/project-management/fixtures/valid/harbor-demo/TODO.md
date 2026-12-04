# Harbor demo

**Goal:** publish the tide table and the harbor map.
**Next action:** finish the harbor map page (HB-4).
**Blocker:** station coordinates (HB-6).

<!-- board:start v1 -->
| ID | Column | Type | Priority | Owner | Depends on | Parent | Sprint | Milestone | Resume | Reason | Item |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HB-1 | Done | task | P1 | Ana | | | SPRINT-1 | MS-1 | | | Set up the tide data import |
| HB-2 | Done | task | P1 | Ana | HB-1 | | SPRINT-1 | MS-1 | | | Publish the tide table |
| HB-3 | Cancelled | task | P3 | | | | SPRINT-1 | MS-1 | | Descoped: the moon-phase widget moved to a later release | Add a moon-phase widget |
| HB-4 | In Progress | task | P1 | Ben | HB-2 | | SPRINT-2 | MS-2 | | | Add the harbor map page |
| HB-5 | Ready | task | P2 | | | HB-4 | SPRINT-2 | MS-2 | | | Draw the pier icons |
| HB-6 | Blocked | task | P2 | Ben | HB-4 | | SPRINT-2 | MS-2 | Ready | Waiting for the harbor office to confirm station coordinates | Show the tide station on the map |
| HB-7 | Ready | bug | P1 | | | | SPRINT-2 | MS-2 | | | Tide table shows yesterday after midnight |
| HB-8 | Cancelled | bug | P2 | | | | | | | duplicate of HB-7 | Midnight rollover shows the wrong day |
| HB-9 | Backlog | task | P3 | | | | | | | | Add a printable tide poster (A3 \| A4) |
<!-- board:end -->

## Notes

Rows below sit outside the managed section, so they are plain text:

| HB-99 | Cancelled | bug | not a real row |
| Status | 100% |
