# Warranty & Lifecycle Tracking

Track purchase dates, warranty expiration, and end-of-life dates for your devices. The home page warns you when warranties are about to expire.

## How It Works

Each device now has three optional date fields:

| Field | Purpose |
|-------|---------|
| Purchase Date | When the device was bought |
| Warranty Expiry | When the manufacturer warranty ends |
| End of Life Date | When the vendor stops supporting the product |

## Setting Warranty Info

1. Navigate to any device detail page (`/devices/{id}`)
2. Find the **Warranty & Lifecycle** card (below Physical Location)
3. Enter dates in `YYYY-MM-DD` format
4. Click **Save Warranty**

A status indicator shows:
- ✓ Green — warranty valid with days remaining
- ⚡ Orange — warranty expires within 30 days
- ⚠️ Red — warranty already expired

## On the Home Page

A warranty that ends within 30 days, or has already ended, has a row under **Needs attention**. It shows the days left (or **Today** or **Expired**) and a **View** button that opens the device.

## Tips

- Set warranty dates when you first add devices — easier than tracking down receipts later
- Use End of Life date for hardware that's been EOL'd by the vendor (e.g. old UniFi models)
- The 30-day warning window gives you time to plan replacements or renewals
- Pair with custom fields for additional lifecycle data (vendor contact, support contract number)
