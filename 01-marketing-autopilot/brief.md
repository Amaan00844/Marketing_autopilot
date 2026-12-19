# Project 01: Marketing autopilot

## The situation

**Millet Mama** (a fictional company) is a 6-person startup in Pune selling millet-based snacks online. They have good products and no marketing team. The founder writes social posts at midnight when she remembers, which isn't often. Their Instagram went quiet for three weeks last month. Their LinkedIn has 11 posts in total. The email list of 2,300 people hasn't received a newsletter since Diwali.

They can't afford an agency or a social media manager. They have a little money for software and AI. They want marketing that runs on autopilot: content planned, written, approved and published on schedule, with a human checking in for a few minutes a day.

## The outcome we want

Build the marketing operations system Millet Mama would actually use. A busy founder should be able to:

- See what's going out this week and this month, across channels, in one place.
- Generate on-brand posts, captions and newsletters for their topics in a few clicks, in the right format for each channel.
- Review, edit and approve content quickly, or let low-risk content go out on its own.
- Have content **actually publish** to real channels at the scheduled time, without anyone being online.
- Know what happened afterwards: what was published, what failed and why, and how each post performed.

Which channels, how scheduling works, what "approval" means, and how much the AI does are your decisions. Make them for a tiny team with a tiny budget, and explain them in your BUILD_LOG.

## What we give you

In the `data/` folder:

- `company_profile.md`: who Millet Mama is, their customers, products and goals.
- `brand_voice.md`: how they sound, words they use and avoid, things they must never say.
- `content_pillars.csv`: their 5 content themes, with how often each should appear.
- `topics.csv`: 30 topic ideas to start with.
- `products.csv`: their 8 products with prices and key facts.

Everything else, including social media accounts, AI models and email services, you set up yourself, using free tiers and test accounts.

## Real publishing is required

Your system must publish to **at least two real channels** through their official APIs, using test or dummy accounts you create. Examples include a LinkedIn page or profile, an Instagram professional account, X, a Telegram channel, a Discord server, a Facebook page or an email list. Some platforms are harder to get API access for than others. Finding a workable path, and explaining what you tried, is part of the task.

Don't post from real company or customer accounts. Create your own test accounts.

## How we'll test it

- We'll open your app, add a topic we choose, generate content for two channels, approve it and schedule it for 10 minutes later. Then we'll close the browser. It must publish on time.
- We'll look at the published posts on your test accounts.
- We'll check what happens when publishing fails, for example an expired or revoked token, or a platform error. Does anyone find out? Does it retry? Does it post twice?
- We'll check the content: does it sound like Millet Mama, follow the brand rules, and fit each channel's format and limits?
- We'll check whether the founder can see the month at a glance and what performed well.

## Limits

- Never publish anything that breaks the "never say" rules in `brand_voice.md`, such as health or medical claims.
- No scraping or automating a logged-in browser to post. Use official APIs.
- Keep API keys and access tokens out of your code and out of your frontend.
