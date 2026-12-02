import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # --- ReelStats API ---
    BOT_TOKEN = os.environ.get("BOT_TOKEN")
    REELSTATS_API_URL = os.environ.get(
        "REELSTATS_API_URL", "https://campaign.influence.technology"
    )

    # --- Slack ---
    SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN")
    SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET")
    # Fallback channel — used when a per-type channel below isn't set.
    SLACK_CHANNEL_ID = os.environ.get("SLACK_CHANNEL_ID")

    # --- Slack OAuth (for per-brand install links) ---
    # Create an app at https://api.slack.com/apps, enable "Distribution", then
    # copy Client ID / Client Secret here. SLACK_OAUTH_REDIRECT_URI must match
    # the redirect URL registered on the Slack app (e.g.
    # https://your-domain/slack/oauth_redirect).
    SLACK_CLIENT_ID = os.environ.get("SLACK_CLIENT_ID")
    SLACK_CLIENT_SECRET = os.environ.get("SLACK_CLIENT_SECRET")
    SLACK_OAUTH_REDIRECT_URI = os.environ.get("SLACK_OAUTH_REDIRECT_URI")
    # Scopes requested during install. `incoming-webhook` causes Slack to prompt
    # the installing user to pick a channel, which is the channel the bot will
    # post to for that workspace. `chat:write.public` lets the bot post to that
    # channel (when public) without first being invited — without it, posts to a
    # channel the bot hasn't been added to fail with `not_in_channel`.
    SLACK_OAUTH_SCOPES = os.environ.get(
        "SLACK_OAUTH_SCOPES",
        "chat:write,chat:write.public,channels:read,commands,incoming-webhook,users:read",
    )
    # HMAC key used to sign the `state` param in install URLs. Defaults to the
    # signing secret, but can be overridden.
    SLACK_OAUTH_STATE_SECRET = (
        os.environ.get("SLACK_OAUTH_STATE_SECRET")
        or os.environ.get("SLACK_SIGNING_SECRET")
    )

    # Per-notification-type channels. Each resolves env var → SLACK_CHANNEL_ID
    # → hardcoded channel-name default. Accepts a channel name
    # (e.g. "#content-reviews") or a channel ID (e.g. "C0XXXXXXXXX"). The bot
    # must be a member of each channel or posts fail with `not_in_channel`.
    SLACK_CHANNEL_REVIEWS = (
        os.environ.get("SLACK_CHANNEL_REVIEWS") or SLACK_CHANNEL_ID or "#content-reviews"
    )
    SLACK_CHANNEL_UPLOADS = (
        os.environ.get("SLACK_CHANNEL_UPLOADS") or SLACK_CHANNEL_ID or "#content-uploads"
    )
    SLACK_CHANNEL_PAYMENTS = (
        os.environ.get("SLACK_CHANNEL_PAYMENTS") or SLACK_CHANNEL_ID or "#payment-reminders"
    )
    SLACK_CHANNEL_MILESTONES = (
        os.environ.get("SLACK_CHANNEL_MILESTONES") or SLACK_CHANNEL_ID or "#breakout-content-alerts"
    )
    SLACK_CHANNEL_DEADLINES = (
        os.environ.get("SLACK_CHANNEL_DEADLINES") or SLACK_CHANNEL_ID or "#creator-deadlines"
    )
    # Where the admin team hears about a brand submitting a new product or a
    # new campaign setup form (from the brand dashboard, from the sign-up
    # flow, or from the admin's own "New campaign" button on the dashboard).
    SLACK_CHANNEL_NEW_PRODUCTS = (
        os.environ.get("SLACK_CHANNEL_NEW_PRODUCTS") or SLACK_CHANNEL_ID or "#new-products"
    )
    SLACK_CHANNEL_NEW_CAMPAIGNS = (
        os.environ.get("SLACK_CHANNEL_NEW_CAMPAIGNS") or SLACK_CHANNEL_ID or "#new-campaigns"
    )
    # Where the team hears about someone asking for an invite on the website
    # ("Ask for an invite" → the campaigns dashboard's waitlist). Approve or
    # decline them on the dashboard's Invites page.
    SLACK_CHANNEL_INVITE_REQUESTS = (
        os.environ.get("SLACK_CHANNEL_INVITE_REQUESTS") or "#invite-requests"
    )

    # Optional Slack mention prepended to inbound creator/brand chat pings in
    # SLACK_CHANNEL_REVIEWS. Chat pings thread under the original "content to be
    # reviewed" post so the whole conversation stays grouped, but Slack doesn't
    # notify channel members of thread replies unless they follow the thread.
    # Those pings are therefore also broadcast to the channel; setting this adds
    # a mention so the team gets a hard notification even if they've muted the
    # channel. Accepts a user-group handle ("<!subteam^S012ABC3>"), a user
    # ("<@U012ABC3>"), or "<!here>" / "<!channel>". Unset = broadcast only.
    SLACK_REVIEWS_NOTIFY = os.environ.get("SLACK_REVIEWS_NOTIFY") or None

    # --- Email (Resend HTTP API) ---
    # Railway blocks outbound SMTP on most plans, so we send via Resend's HTTPS
    # API instead of Gmail SMTP. Domains useinfluence.xyz and influence.technology
    # must be verified on the Resend account that issued RESEND_API_KEY.
    RESEND_API_KEY = os.environ.get("RESEND_API_KEY")
    EMAIL_FROM_ADDRESS = os.environ.get("EMAIL_FROM_ADDRESS", "jennifer@useinfluence.xyz")
    EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "Jennifer - INFLUENCE")
    # Reply-To header so creator replies land in a real inbox instead of
    # bouncing back through Resend's MAIL FROM. Defaults to the From
    # address; override with EMAIL_REPLY_TO env var if you want replies
    # routed somewhere else (e.g. a shared team inbox).
    EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO") or os.environ.get(
        "EMAIL_FROM_ADDRESS", "jennifer@useinfluence.xyz"
    )

    # --- Application ---
    # Host/port binding is handled by gunicorn ($PORT on Railway), not here.
    DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///influence_bot.db")
    # Railway/Heroku sometimes hand out the legacy "postgres://" scheme, which
    # SQLAlchemy 2.0 no longer recognizes. Normalize to "postgresql://" so a
    # Railway Postgres DATABASE_URL works without any manual editing.
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

    # Poll interval for the safety-net fallback. Real-time notifications come
    # from ReelStats webhooks; this loop catches anything a dropped webhook
    # missed. Prefer POLL_INTERVAL_SECONDS; POLL_INTERVAL_MINUTES is legacy.
    _poll_seconds = os.environ.get("POLL_INTERVAL_SECONDS")
    if _poll_seconds is not None:
        POLL_INTERVAL_SECONDS = int(_poll_seconds)
    elif os.environ.get("POLL_INTERVAL_MINUTES") is not None:
        POLL_INTERVAL_SECONDS = int(os.environ["POLL_INTERVAL_MINUTES"]) * 60
    else:
        POLL_INTERVAL_SECONDS = 60

    # --- Post-deadline chase ladder ---
    # Deadlines are calendar dates with no zone attached ("2026-08-24"), and
    # the creators working to them are in the US. Comparing such a date to a
    # UTC server clock marks a Californian creator overdue at 5pm on the day
    # it is still due, so the whole ladder reads "today" in this zone instead.
    # Pacific is deliberate: it is the latest continental US zone, so nobody
    # is ever chased while it is still their deadline day anywhere in the
    # country.
    CHASE_TIMEZONE = os.environ.get("CHASE_TIMEZONE", "America/Los_Angeles")
    # Days past the deadline each rung is due on. The poll runs every minute,
    # so without a send window a final notice lands at 12:01am; rungs only go
    # out between these hours, local to CHASE_TIMEZONE.
    CHASE_SEND_HOUR_START = int(os.environ.get("CHASE_SEND_HOUR_START", "9"))
    CHASE_SEND_HOUR_END = int(os.environ.get("CHASE_SEND_HOUR_END", "17"))
    # Comma-separated day offsets for the four rungs, in order. Config rather
    # than constants so the cadence is tuned from Railway, not a deploy.
    CHASE_RUNG_DAYS = os.environ.get("CHASE_RUNG_DAYS", "1,3,7,10")
    # A creator who submitted a draft or logged a post this recently is
    # already moving; the ladder holds rather than nagging them.
    CHASE_ACTIVITY_SNOOZE_DAYS = int(
        os.environ.get("CHASE_ACTIVITY_SNOOZE_DAYS", "3")
    )

    # --- Inbound creator replies ---
    # Resend only sends; a creator who replies to a chase lands in a human
    # inbox the bot never reads, and the ladder keeps climbing past someone
    # who already answered. Turning this on gives each chase email a
    # per-chase Reply-To so replies come back here and can be acted on.
    #
    # Off by default: it moves Reply-To away from the human inbox, so it
    # should only go on once the inbound domain is actually routing.
    CHASE_INBOUND_ENABLED = (
        os.environ.get("CHASE_INBOUND_ENABLED", "").strip().lower()
        in ("1", "true", "yes", "on")
    )
    # Domain the per-chase Reply-To addresses live on. Must be configured as
    # a receiving domain in Resend, pointed at POST /webhook/resend.
    CHASE_REPLY_DOMAIN = os.environ.get(
        "CHASE_REPLY_DOMAIN", "reply.useinfluence.xyz"
    )
    # Signing secret for the Resend webhook (Svix scheme, "whsec_…"). Without
    # it the inbound route refuses every request rather than trusting unsigned
    # input — this path can move a contracted deadline.
    RESEND_WEBHOOK_SECRET = os.environ.get("RESEND_WEBHOOK_SECRET")
    # The inbound webhook carries metadata only; the body is fetched from the
    # receiving API by email id. Configurable because the path is the one part
    # of this integration most likely to move.
    RESEND_RECEIVING_API_URL = os.environ.get(
        "RESEND_RECEIVING_API_URL", "https://api.resend.com/emails/receiving"
    )

    # --- Creator <-> Brand chat spaces ---
    # Public base URL the bot is reachable at (used to build magic links sent
    # to creators by email and brand "Open Chat Space" buttons in Slack).
    # Falls back to deriving from SLACK_OAUTH_REDIRECT_URI if set, else None
    # (chat magic links won't work until configured).
    @staticmethod
    def _derive_public_base_url() -> str | None:
        explicit = os.environ.get("PUBLIC_BASE_URL")
        if explicit:
            return explicit.rstrip("/")
        redirect = os.environ.get("SLACK_OAUTH_REDIRECT_URI")
        if not redirect:
            return None
        # e.g. https://host.example/slack/oauth_redirect -> https://host.example
        from urllib.parse import urlparse
        parsed = urlparse(redirect)
        if not parsed.scheme or not parsed.netloc:
            return None
        return f"{parsed.scheme}://{parsed.netloc}"

    # Resolved lazily through PUBLIC_BASE_URL property.
    CHAT_SECRET_KEY = (
        os.environ.get("CHAT_SECRET_KEY")
        or os.environ.get("SLACK_SIGNING_SECRET")
    )
    CHAT_ADMIN_TOKEN = os.environ.get("CHAT_ADMIN_TOKEN")
    CHAT_UPLOADS_DIR = os.environ.get(
        "CHAT_UPLOADS_DIR", "/tmp/influence_chat_attachments"
    )
    CHAT_MAX_ATTACHMENT_BYTES = int(
        os.environ.get("CHAT_MAX_ATTACHMENT_BYTES", str(10 * 1024 * 1024))
    )
    # Magic-link / session lifetimes (seconds).
    CHAT_MAGIC_LINK_TTL = int(os.environ.get("CHAT_MAGIC_LINK_TTL", str(7 * 24 * 3600)))
    CHAT_SESSION_TTL = int(os.environ.get("CHAT_SESSION_TTL", str(14 * 24 * 3600)))
    # Brand magic links are baked into Slack review messages at post time, so
    # they need to outlive the typical 7-day creator link. Default 90 days.
    CHAT_BRAND_LINK_TTL = int(os.environ.get("CHAT_BRAND_LINK_TTL", str(90 * 24 * 3600)))

    # --- AI drafting (Anthropic / Claude) ---
    # Powers the "draft with AI" button on the admin side of the review chat.
    # With ANTHROPIC_API_KEY unset the button isn't rendered and the endpoint
    # answers 503 — the chat itself is unaffected.
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5")
    CLAUDE_MAX_TOKENS = int(os.environ.get("CLAUDE_MAX_TOKENS", "4000"))
    # Thinking depth / token spend: low | medium | high | xhigh | max. A draft
    # has to read the thread, decide what to actually ask for and land a
    # specific voice, so "medium" buys noticeably better replies than "low"
    # without making the composer feel slow.
    CLAUDE_EFFORT = os.environ.get("CLAUDE_EFFORT", "medium")
    # How many recent chat messages are fed to the model as context.
    AI_DRAFT_CONTEXT_MESSAGES = int(os.environ.get("AI_DRAFT_CONTEXT_MESSAGES", "40"))

    # --- Campaign updates to creators over WhatsApp ---
    # The outreach service (Influence-Inc/Outreach_Email_Automation) holds the
    # creators' phone numbers, the WhatsApp Business credentials and the approved
    # message templates; this bot holds the events (draft submitted, approved,
    # brand feedback, post link, deliverables complete). Setting both vars lets
    # the bot report those events there so the creator hears about them on
    # WhatsApp — see services/creator_updates.py.
    #
    # OUTREACH_BOT_TOKEN must match the OUTREACH_BOT_TOKEN set on the outreach
    # service. With either unset, campaign updates are skipped entirely and the
    # bot's Slack + email notifications behave exactly as before.
    OUTREACH_API_BASE = os.environ.get("OUTREACH_API_BASE") or None
    OUTREACH_BOT_TOKEN = os.environ.get("OUTREACH_BOT_TOKEN") or None
    OUTREACH_API_TIMEOUT = int(os.environ.get("OUTREACH_API_TIMEOUT", "10"))

    # --- Testing ---
    # If set, the bot only processes the campaign with this exact name.
    # Leave empty/unset in production to process all campaigns.
    TEST_CAMPAIGN_NAME = os.environ.get("TEST_CAMPAIGN_NAME") or None


Config.PUBLIC_BASE_URL = Config._derive_public_base_url()
