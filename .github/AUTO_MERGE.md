# Auto merge

`auto-merge.yml` merges an open PR every 10 minutes when it is not a draft, has no conflict, every check is green, and the author is the owner or Dependabot.
To stop a PR from merging: add the label `hold` or put `[hold]` in the title.
