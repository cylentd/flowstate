# UX laws

Eight laws, each turned into something you can check on a screen.

| Law | What it says | Check |
| --- | --- | --- |
| Fitts's law | Time to hit a target grows with distance and shrinks with size. | Primary actions are big and near where the hand or pointer already is. Destructive actions are far from them. |
| Bigger hit areas | The tappable area can exceed the visible one. | Every touch target is at least 44 × 44 px (pad it with a pseudo-element if the icon is small). Hit areas of neighbours never overlap. |
| Hick's law | Decision time grows with the number of choices. | One primary choice per screen. Long option lists are grouped, searchable, or have a recommended default. |
| Miller's law | Working memory holds a handful of items. | Chunk long strings (phone numbers, codes) and long lists into groups of about 3–5. Never ask the user to remember something from a previous screen. |
| Doherty threshold | Responses under ~400 ms keep people in flow. | Every action shows feedback within 100 ms (press state), and anything slower than ~400 ms shows progress. Use optimistic UI where safe. |
| Postel's law | Be liberal in what you accept, strict in what you send. | Inputs accept spaces, dashes, any case and pasted formatting, then normalise. Errors name the fix, not the rule. |
| Jakob's law | Users spend most of their time on other sites. | Use the conventions they know: logo top-left goes home, search looks like search, links look like links. Be original in the content, not the controls. |
| Frequency of use | What is used most should be easiest to reach. | Rank actions by use. The most frequent are one tap away; rare ones can live in a menu. |
