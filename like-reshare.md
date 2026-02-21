Plan: Like + Reshare Automation

Goal
Automate liking and resharing a list of LinkedIn post share URLs using the existing Playwright + stealth session and a dedicated state machine.

Steps
1. Define a posts input CSV
   - New file: assets/inputs/post_share_urls.csv
   - Required column: url (or share_url)
   - Bridge v1 mode additionally supports append-only JSONL ingress:
     `assets/bridge/ingress/events.jsonl` (`type=bridge.event.v1`)
2. Add a post state machine
   - New enum in linkedin/navigation/enums.py: PostState (DISCOVERED, LIKED, RESHARED, COMPLETED, FAILED)
3. Add a posts table + DB helpers
   - New model: Post (share_url as primary key, state, timestamps)
   - New helpers: linkedin/db/posts.py to add URLs, normalize URLs, get/set state
4. Implement Playwright actions
   - New module: linkedin/actions/post.py
   - Open post URL, detect liked/reshared state, click Like and Repost/Reshare with fallbacks
5. Add a campaign runner
   - New module: linkedin/campaigns/like_reshare.py with a state-machine loop
6. Add a CSV launcher and entry point
   - New module: linkedin/post_csv_launcher.py to load share URLs and start the campaign
   - Bridge mode emits append-only outcomes JSONL:
     `assets/bridge/egress/outcomes.jsonl` (`type=bridge.outcome.v1`)
   - Update main.py to allow selecting this campaign via CLI
7. Config updates
   - Add post_input_csv to assets/accounts.secrets.template.yaml
   - Read post_input_csv in linkedin/conf.py
8. Tests (optional but recommended)
   - URL normalization and state transitions in tests/db
