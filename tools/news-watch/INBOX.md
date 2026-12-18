# News watch inbox (never merge)
This branch only exists so pull request "News watch inbox" stays open. The GitHub news watcher
(.github/workflows/news-watch.yml) posts each batch of qualifying trailers and big stories as a
comment on that PR. The Claude growth session subscribes to the PR, so each comment wakes it.
No Anthropic token is needed: the workflow comments with GitHub's built-in token.
