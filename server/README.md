# Orbit Hop play-count server

Cloudflare Worker + KV. Free plays refill on the server clock (+1 / 30 min, max 5). Paid plays are added only after Toss Payments confirms the payment server-side.

Setup (one time):
1. Cloudflare: create a KV namespace, an API token (Edit Cloudflare Workers template).
2. GitHub repo secrets: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, CF_KV_ID, TOSS_SECRET_KEY, TOKEN_SECRET (any long random string).
3. Run the "Deploy play-count server" workflow. Put the Worker URL into `API` in orbit-hop/index.html, shop.html, success.html, and the Toss client key into shop.html.

Limitation: players are identified by a signed token kept in the browser. Clearing browser data creates a new player with fresh free plays; stronger protection needs a login.
