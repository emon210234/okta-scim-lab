# Lab guide: Okta SCIM provisioning to a Python SCIM server

Goal: Okta creates, updates and deactivates users in "my app" automatically (SCIM 2.0), and I can debug it from logs when it breaks.


Time: about 2 hours.

## What's here
- `scim_server.py`: the SCIM 2.0 server (Flask). Users are stored in `users.json`, and every request and response is logged to `scim.log`.
- Keep your own troubleshooting notes as you go: write down every error you hit, where you saw it and how you fixed it. The troubleshooting section of `README.md` is the write-up from my run.

## Steps

### 1. Okta account (about 10 min)
1. Go to https://developer.okta.com/signup/ and sign up for the free plan ("Integrator Free Plan" or similar).
2. Verify your email, set a password and set up MFA.
3. Open the **Admin Console**.

### 2. Add the SCIM app in Okta (about 10 min)
1. Go to **Applications → Applications → Browse App Catalog**.
2. Search for **"SCIM 2.0 Test App (OAuth Bearer Token)"**, then click **Add Integration**. Keep the default name and click Next, then Done.
   - If you can't find it: **Create App Integration → SAML 2.0**, then turn on SCIM provisioning on the app's General tab. The SCIM settings are then on that app instead.

### 3. Start the server and the tunnel (2 terminals)
Terminal 1:
```
cd okta-scim-lab
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python scim_server.py
```
Terminal 2:
```
cloudflared tunnel --url http://localhost:5000
```
Copy the `https://xxxx.trycloudflare.com` address it prints. Every time cloudflared restarts you get a new address, and you have to put the new one into Okta.

### 4. Connect Okta to the server (about 10 min)
1. In the app, open the **Provisioning** tab, click **Configure API Integration**, then tick **Enable API integration**.
2. Fill in:
   - Base URL: `https://xxxx.trycloudflare.com/scim/v2`
   - API Token: `lab1-secret-token`
3. Click **Test API Credentials**. It should succeed, and Terminal 1 shows a `GET /scim/v2/Users` request. Click Save.
4. Go to **Provisioning → To App → Edit**, enable **Create Users**, **Update User Attributes** and **Deactivate Users**, then click Save.

### 5. Provision users (about 20 min)
1. Go to **Directory → People → Add person**. Create 2 test people, for example `test.alice@example.com` and `test.bob@example.com`. Choose "I will set password" and give any password.
2. In the app's **Assignments** tab, click **Assign → Assign to People** and assign both.
3. Watch Terminal 1. Okta first searches (`GET ...filter=userName eq ...`), then creates the user (`POST`). Open `users.json` to see them stored.
4. Change Alice's first name in Okta. You'll see a `PUT`.
5. Unassign Bob. You'll see a `PATCH` with `"active": false`.

Write down in your notes what each Okta action sent, with the method, the path and one line of the JSON.

### 6. Break it on purpose and debug it (about 30 min), the most important part
Do each case, then find the cause from **both** sides: Okta's **Reports → System Log** (or the app's provisioning errors / Dashboard → Tasks) and the server's `scim.log`.

| # | Break | Expected symptom |
|---|-------|------------------|
| A | Stop the server (Ctrl+C). Run `$env:SCIM_TOKEN="new-token"`, start the server again, then update a user in Okta. (Afterwards, close that terminal or run `Remove-Item Env:SCIM_TOKEN` to go back to the normal token.) | 401 Unauthorized |
| B | Stop cloudflared, then update a user in Okta | Okta can't reach the URL (a timeout or 5xx) |
| C | Restart cloudflared (you get a new URL) but don't update Okta | Same as B, even though both programs are running |
| D | In Okta, assign a person whose username already exists in `users.json` but with different letter case | Does Okta match them or create a duplicate? Check the GET filter. |

For each case, write down what the symptom was, where you saw it, what caused it and how you fixed it.

### 7. Finish
- Fix everything so provisioning works again.
