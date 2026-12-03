# FloraGrove landing page

Static page (`index.html`) plus one serverless function (`api/waitlist.js`) that relays waitlist signups to the
FloraGrove API (`POST /api/waitlist` on the backend, which stores and rate limits them). The function holds **no database
login**.

## Deploy (Vercel)
1. Import the repo in Vercel and set **Root Directory** to `grove-landing`.
2. Add two environment variables:
   - `API_URL`: the backend's public address, no trailing slash (for example `https://<service>.onrender.com`).
   - `LANDING_SHARED_SECRET`: a long random value. Set the **same** value on the backend (Render). It lets the backend count signups per visitor; without it, every visitor would count as this function's address and the whole site would be limited to 10 signups an hour.
3. **Remove `MONGO_URL` from this Vercel project.** It is no longer used here, and removing it is the point of this change.
4. The backend sleeps when idle on the free plan. The page wakes it when it loads (a `GET /api/waitlist`), so the first signup after a quiet spell usually works; if it doesn't, trying again does.

## Local check
`npm test` runs the function's tests (no install needed, Node 18 or later).
