# NilamTech

**Crop price forecasts and SMS advice for Tamil Nadu farmers.**

NilamTech is a free service that looks at past mandi prices, predicts where a crop's price may go by harvest
time, and sends you a short SMS when a crop looks worth planting. No app, no login, no cost — just your
phone number and a few details about your land.

> ℹ️ NilamTech is an independent student project. It is not a government service and is not connected with
> ICAR, AgMarknet or any ministry. Forecasts are estimates, not guarantees — always check your local mandi
> rate before deciding what to plant.

---

## What you get

- **A monthly SMS** with the top crops for your district and soil, in **English or Tamil**.
- **Sowing and harvest timing** for each recommended crop.
- **Expected price** compared with the last 12 months' average.
- **A simple website** to see this season's picks for your district and soil.
- **A helper** that answers registration and crop questions in English or Tamil.
- **Control over your data** — ask us to stop SMS or delete your details at any time.

---

## Who it is for

Tamil Nadu farmers who grow cereals and millets and want a simple hint about what may sell well at harvest.
You do not need a smartphone app or computer skills — a basic mobile phone is enough for SMS alerts.

---

## How it works (in plain words)

1. **We study past prices.** We use years of public mandi price data from AgMarknet for Tamil Nadu.
2. **We estimate harvest-time prices.** For crops with enough history, we carry the recent price pattern
   forward to the months when the crop would be harvested.
3. **We compare with the usual price.** A crop is picked if its expected harvest price is at least **5% above**
   its last 12-month average.
4. **We match it to your land.** Picks are ranked for your district and soil type.
5. **We text you.** After each monthly forecast update, registered farmers get a short SMS with their top picks.

Forecasts use statistics, not magic. Weather, pests, policy changes and market shocks can change prices in
ways no one can predict. Read [How it works](https://nilamtech.example/how-it-works/) on the website for a
longer plain-language explanation.

---

## Register for SMS alerts

Registration is **free**, takes about **2 minutes**, and has **three short steps**.

### Step 1 — About you

- **Your name** — full name.
- **Mobile number** — a 10-digit Indian mobile number, e.g. `98765 43210`. `+91` or `0` in front is fine.
- **Language for SMS alerts** — English or Tamil.

We use your mobile number only to send crop alerts. We never ask for OTPs or passwords.

### Step 2 — Your land

- **District** — choose the Tamil Nadu district where you farm. NilamTech covers Tamil Nadu only.
- **Village or town** — optional.
- **Land you farm** — enter a number like `2.5` and choose **acres**, **cents** or **hectares**. A rough
  estimate is fine.
- **Soil type** — red, black, alluvial (river), sandy, clay/loam or laterite. If you are not sure, choose
  **Not sure**.
- **Main water source** — canal/river, borewell, open well, tank/pond, rain only, or more than one source.
- **Crops you grow or want alerts for** — optional. Tick any you like; leave all unticked to hear about every
  crop we cover.

### Step 3 — Terms and consent

1. Check your details on the review panel.
2. Read the terms and disclaimers. In short: forecasts are estimates, and NilamTech is not responsible for
   any loss.
3. Tick **both boxes** — one to confirm you have read the terms, one to agree to receive SMS alerts.
4. Press **Register**.

You will see a confirmation page. There is **no OTP and no app**. We text you about once a month after each
forecast update, in your chosen language.

### Already registered or need to change something?

This website does not have farmer logins. To change your number or details, stop SMS, or delete your data,
contact us using the details in the website footer. Include your registered mobile number — **never send
passwords or OTPs**.

---

## Using the website

| Page | What it is for |
|---|---|
| **Home** | This season's crop picks for your district and soil, an updates ticker, and the crops we cover |
| **How it works** | A plain-language explanation of forecasts and their limits |
| **Register** | The three-step SMS registration form |
| **Assistant** | Ask short questions about registration, crops, forecasts, SMS or your data — English or Tamil |
| **Terms** | Full terms and disclaimers |
| **Credits** | About the student project (Envision 2K26) |

**Display options** in the header on every public page: **Dark mode**, **High contrast**, **E-reader**
(calmer text layout, floating chat hidden) and text size **A- / A / A+**. Your choices stay saved in your
browser.

### The assistant

The helper can answer short questions such as:

- `help` — see all topics
- `how to register` / `register`
- `phone number`, `district`, `soil`, `water`, `land`, `terms`
- `step 1`, `step 2`, `step 3`, `after register`
- `best crops for my district`, `tell me about ragi`
- `stop SMS`, `delete my data`

It is a rule-based helper, not an AI chatbot: it follows fixed rules, never stores your conversation, and
cannot change accounts. Questions typed in Tamil get replies in Tamil.

---

## SMS alerts and your data

- Alerts are sent about **once a month** after each forecast update, in **English or Tamil**.
- Your mobile operator may charge for SMS. We cannot promise every message arrives on time.
- We keep your registration details to send alerts and understand which crops farmers care about. We do
  not sell your mobile number.
- To **stop SMS** or **delete your data**, contact us using the footer details. We verify the request using
  your registered mobile number.
- An Owner can stop SMS (keeping your account) or delete your account, crop choices and SMS records.
- SMS records are removed automatically **50 days** after sending. A deletion record keeps only the date,
  action and admin — no name or phone number.

---

## Frequently asked questions

**Is NilamTech free?**
Yes. Registration and SMS advice are free. Your mobile operator may charge for SMS.

**Do I need an app or a smartphone?**
No. A basic phone that receives SMS is enough.

**Do I need to log in?**
No. There are no farmer logins. Register once and we text you.

**Will I get SMS in Tamil?**
Yes — choose Tamil during registration. The assistant also replies in Tamil if you ask in Tamil.

**Which areas do you cover?**
Tamil Nadu only, across its districts. If your district does not have enough local market history, we use
Tamil Nadu-wide picks.

**Can you guarantee the price?**
No. Forecasts are statistical estimates based on past mandi prices. Weather, pests, policy and market shocks
can change prices. Check your local mandi rate before you decide what to plant.

**How do I stop SMS or delete my data?**
Contact us using the footer details on the website and tell us your registered mobile number. We will
verify the request before making changes.

---

## For the team

Technical setup, data pipeline, forecasting, deployment, admin tools and troubleshooting live in:

- [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) — developer and maintainer reference
- [docs/DATA_AND_ACCOUNTS.md](docs/DATA_AND_ACCOUNTS.md) — internal data, account, retention and deletion policy
