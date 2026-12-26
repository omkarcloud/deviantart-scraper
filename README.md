# 🚀 DeviantArt Scraper

DeviantArt Scraper is a **free and open-source** scraper that gets you **unlimited** detailed DeviantArt data for free.

## ✨ What Can I Get?

- 🎨 **790M+ artworks** — image links, title, description, tags, views, favourites, comments, downloads, price & file size
- 👩‍🎨 **115M+ member profiles from 240+ countries** — bio, emails, website, social links, country, watchers & badges
- 🖼️ **Full galleries, favourites & comments** — every folder of an artist, every artwork they saved, every comment and reply
- 🏆 **Daily Deviations back to 2001** — the art DeviantArt's team picks each day, plus what's on its home page right now

## 🎨 Example: A Full DeviantArt Artwork

```json
{
  "id": 575525837,
  "uuid": "eb33a82b-04bd-fbdb-c911-aabafa5dadc6",
  "title": "BaTMaNT",
  "link": "https://www.deviantart.com/artgerm/art/BaTMaNT-575525837",
  "short_link": "http://fav.me/d9inikt",
  "type": "image",
  "file_type": "jpeg",
  "published_at": "2015-12-01T08:57:53Z",
  "description": "Special crossover variant cover for DC Comics. First time drawing the turtles.",
  "tags": ["batman", "dc", "tmnt"],
  "image": {
    "link": "https://images-wixmp-ed30a86b8c4ca887773594c2.wixmp.com/f/a30f6f6e-e2ca-4cb8-a4ff-b772bbf…",
    "width": 856,
    "height": 1300
  },
  "original_file": { "type": "jpeg", "width": 856, "height": 1300, "size_bytes": 480531 },
  "is_ai_generated": false,
  "stats": { "views": 185792, "favourites": 6724, "comments": 293, "downloads": 0, "private_collections": 1 },
  "author": {
    "id": 623975,
    "username": "Artgerm",
    "link": "https://www.deviantart.com/artgerm",
    "avatar_link": "https://a.deviantart.net/avatars-big/a/r/artgerm.gif"
  }
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free DeviantArt Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/deviantart-scraper
cd deviantart-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

On a home or office connection, that's all you need. DeviantArt refuses cloud servers (AWS, Google Cloud), so on a server set `DEVIANTART_PROXY=http://user:pass@host:port` to a residential proxy.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/deviations/details?deviation=575525837"
```

```json
{
  "id": 575525837,
  "uuid": "eb33a82b-04bd-fbdb-c911-aabafa5dadc6",
  "title": "BaTMaNT",
  "link": "https://www.deviantart.com/artgerm/art/BaTMaNT-575525837",
  "type": "image",
  "file_type": "jpeg",
  "published_at": "2015-12-01T08:57:53Z",
  "description": "Special crossover variant cover for DC Comics. First time drawing the turtles.",
  "tags": ["batman", "dc", "tmnt"],
  "image": {
    "link": "https://images-wixmp-ed30a86b8c4ca887773594c2.wixmp.com/f/a30f6f6e-e2ca-4cb8-a4ff-b772bbf…",
    "width": 856,
    "height": 1300
  },
  "original_file": { "type": "jpeg", "width": 856, "height": 1300, "size_bytes": 480531 },
  "stats": { "views": 185730, "favourites": 6724, "comments": 293, "downloads": 0 },
  "author": { "id": 623975, "username": "Artgerm", "link": "https://www.deviantart.com/artgerm" }
}
```

All 11 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

11 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Deviation Details | `/deviations/details` | One artwork in full: image, tags, description, stats, price and artist |
| Search Deviations | `/deviations/search` | 790M+ artworks by keyword, up to 10,008 results a search |
| Deviation Comments | `/deviations/comments` | Every comment and reply, with date, likes and commenter |
| Similar Deviations | `/deviations/similar` | Artworks that look like the one you picked |
| Daily Deviations | `/deviations/daily` | The team's picks for any day back to 2001 |
| Popular Deviations | `/deviations/popular` | What's on DeviantArt's home page right now |
| Tag Deviations | `/tags/deviations` | A tag's artworks, recommended or newest first |
| User Details | `/users/details` | Bio, emails, website, socials and stats (website contacts: hosted API only) |
| User Deviations | `/users/deviations` | An artist's whole gallery, by folder or keyword |
| User Favourites | `/users/favourites` | Every artwork an artist saved to favourites |
| User Folders | `/users/folders` | Gallery and favourites folders with their item counts |

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/deviantart-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=deviantart-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/deviantart-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=deviantart-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://deviantart-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/deviations/details",
    params={"deviation": "575525837"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about DeviantArt Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/deviantart-scraper-github-whatsapp)

[![Ask Us by Email about DeviantArt Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20DeviantArt%20Scraper%20API&body=I%20need%20help%20using%20the%20DeviantArt%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/deviantart-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/deviantart-scraper)
