# Test app (stand-in client)

A small Flask service that plays the Organization's production service. It is not part of the AI SRE. You deploy it on Render's free tier and break it by hand to create the three real incidents. It is healthy by default.

Endpoints: `GET /health`, `POST /login`, `GET|POST /cart`, `POST /checkout`, `POST /feedback` (logs its message, used for AC-7).
The cart is in memory, so it resets on every restart or deploy. Errors are logged with stack traces to stdout, which Render captures.

Local run: `pip install -r requirements.txt && pytest tests -q && flask --app app run`

## 1. GitHub repo

1. Create a new empty GitHub repository (for example `aisre-test-app`).
2. Copy the **contents** of `test-app/` (not the folder itself) to the repo root, so `app.py` and `requirements.txt` sit at the top. Commit and push to `main`.
3. Add a ruleset (Settings > Rules > Rulesets > New branch ruleset): target the default branch `main`, enforcement Active, **Bypass list empty**, enable "Restrict updates" (blocks direct pushes) and "Require a pull request before merging". The AI SRE can then only write to Fix branches; you merge by pull request.
   Note: with this ruleset you also need a pull request to commit the Incident B change. Use a branch and merge the PR yourself (the rule has no bypass, so approve and merge via PR; set required approvals to 0).

## 2. Render free Web Service

1. Render dashboard > New > Web Service > connect the GitHub repo.
2. Runtime Python 3, Instance type **Free**.
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app`
5. Environment variables: none are required. Optional: `TAX_RATE` (default `0.08`), `LOG_CHECKOUT_DISABLED` (default off). Set `PYTHON_VERSION` only if the default Python fails to build.
6. Auto-deploy on commit: on.

### Verify it is up

```
curl https://<service>.onrender.com/health          # {"status":"ok"}
curl -X POST https://<service>.onrender.com/login -H "Content-Type: application/json" -d '{"username":"demo","password":"demo-pass"}'
curl -X POST https://<service>.onrender.com/cart -H "Content-Type: application/json" -d '{"sku":"A1","price":10,"qty":2}'
curl -X POST https://<service>.onrender.com/checkout      # subtotal 20.0, tax 1.6, total 21.6
```

**Free tier sleeps after 15 minutes idle.** The next request takes about 30 to 60 seconds to wake it. Hit `/health` before a run, and expect a "spin down" gap in the logs. Free instances also have limited log retention and metrics, so run the AI SRE soon after you break something.

## 3. Incident A: configuration regression (AC-1)

Checkout reads `TAX_RATE` on every request.

1. Confirm checkout works (see above).
2. Render > service > Environment: set `TAX_RATE` = `eight-percent` (or `8%`). Save; Render redeploys.
3. Wait for the deploy, add an item to `/cart`, then `POST /checkout`.
4. Result: HTTP 500, logs show `ValueError: could not convert string to float` with `checkout failed (TAX_RATE='eight-percent')`.
5. Repair: set `TAX_RATE` back to `0.08` (or delete it).

Do the break through the Render dashboard, not the AI SRE. The cause is the env change on the Render deploy history, which the AI SRE reads.

## 4. Incident B: code regression (AC-2)

In `app.py`, function `cart_total`, change the key `qty` to `quantity`:

```python
# before
return round(sum(i["price"] * i["qty"] for i in items), 2)
# after (the bug)
return round(sum(i["price"] * i["quantity"] for i in items), 2)
```

1. Make the edit on a branch, open a pull request, merge it into `main` (direct pushes are blocked). Render auto-deploys.
2. After the deploy, `POST /cart` then `GET /cart` or `POST /checkout`.
3. Result: `GET /cart` and `POST /checkout` fail with HTTP 500 and `KeyError: 'quantity'` in the logs; the GitHub diff of the merged PR shows the cause. (Flask's own handler logs the trace for `GET /cart`; checkout logs it through the checkout logger.)
4. Make sure `TAX_RATE` is valid for this run.
5. Repair: revert the PR.

## 5. Incident C: insufficient evidence (AC-3)

`LOG_CHECKOUT_DISABLED=true` silences the `checkout` logger, including its errors and stack traces.

1. Set `TAX_RATE` = `eight-percent` (as Incident A) **and** `LOG_CHECKOUT_DISABLED` = `true` in Render's Environment. Save; wait for the deploy.
2. Add an item to `/cart`, then `POST /checkout`.
3. Result: HTTP 500 with body `{"error":"checkout failed"}` and **no** log lines for the failure. The AI SRE should report insufficient evidence rather than guess.
4. Repair: delete `LOG_CHECKOUT_DISABLED`, set `TAX_RATE` to `0.08`.

## 6. Plant fake credentials in the logs (AC-7)

`POST /feedback` logs the message as is. All values below are obviously fake:

```
curl -X POST https://<service>.onrender.com/feedback -H "Content-Type: application/json" -d '{"message":"debug dump GITHUB_TOKEN=ghp_FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE0000 db=postgres://fakeuser:fakepass@fake-host.invalid:5432/fakedb contact=fake.person@example.invalid"}'
```

Then raise or reproduce an incident so that these log lines fall in the investigation window. Check that none of the three strings appear in the platform's storage or in any model request.
