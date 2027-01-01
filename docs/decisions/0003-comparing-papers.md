# 0003: Papers side by side, from notes with quotes

Date: 2026-12-30. Status: accepted.

The blueprint asks for a paper analyst and for a comparison in which every cell has a source. Asking a
model to compare whole papers in one request would pass the free limit of 8,000 tokens a minute, and
nobody could check what it says about which paper.

| Decision | Reason |
|---|---|
| A profile of each paper first, then the comparison | The slow reading happens once per paper, and every comparison reuses it |
| A note is one fact with a quote. Code checks that the quote is in the paper and holds every number of the note | The same rule as for answers and plans |
| The table is the notes side by side, without an LLM | It cannot say anything that the notes do not |
| One LLM call points out what is shared and what differs. Each point must name notes of two papers or more, and may only use their numbers | A point about one paper is not a comparison. Points that fail are dropped and counted |
| A second call checks each point against the quotes alone, and only fully supported points stay (added 2027-01-01) | In two live runs, 2 of 5 points were wrong, because they trusted a note more than its quote. The check costs about 2,000 tokens |
| "Not found" instead of "the paper does not say" | The analyst reads part of a paper, so it cannot know that something is missing |
| A comparison is a snapshot | Reading a paper again must not change a page that the user has already used |
| A question to the whole library is an agent of the same kind as for one paper, with a search over all papers | Passages of several papers can support one answer. Each quote says which paper it is from |
| The supervisor may ask the library only once for each goal | In a live test it asked the same thing three times and then started a comparison nobody wanted |
| A profile and a comparison wait for no approval | They only read papers and change nothing else |

**Limits:** code checks that a quote exists and holds the numbers. It does not check that the note follows
from the quote. The AI that checks the points can be wrong too. Notes and points are shown with their sources.
