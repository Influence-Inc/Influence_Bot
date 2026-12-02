"""
Webhook handler for ReelStats server events.

Existing events (immediate Slack messages):
- review_submitted
- video_links_submitted

Live-data events (drive scheduler checks with zero polling delay):
- views_updated
- deliverables_updated
- deadline_check
- creator_updated
"""

import logging

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from config import Config
from models.models import ReviewSubmission, SessionLocal
from services import creator_updates, submission_links
from services.brand_routing import post_to_brand_workspace
from templates.slack_blocks import (
    build_access_requested_blocks,
    build_campaign_setup_submitted_blocks,
    build_product_created_blocks,
    build_review_submitted_blocks,
    build_video_links_submitted_blocks,
)

logger = logging.getLogger(__name__)


def _public_admin_url() -> str | None:
    """The dashboard's Invites page, if REELSTATS_API_URL is a public address.
    On Railway it is often the private *.railway.internal name, which nobody
    in Slack can open, so no button is better than a dead one."""
    base = (Config.REELSTATS_API_URL or "").rstrip("/")
    if not base.startswith("https://") or ".internal" in base:
        return None
    return f"{base}/admin#invites"


class WebhookHandler:
    def __init__(self, slack_client: WebClient, scheduler_service=None):
        self.client = slack_client
        self.scheduler = scheduler_service
        if not Config.SLACK_BOT_TOKEN:
            logger.error(
                "SLACK_BOT_TOKEN is not set — webhook notifications will fail. "
                "Set the SLACK_BOT_TOKEN environment variable."
            )

    def _post_to_slack(
        self, channel: str, text: str, blocks: list[dict], event_label: str
    ) -> tuple[bool, str | None, str | None]:
        """
        Post a message to Slack and return (ok, resolved_channel_id, ts).
        Channel id and ts are needed by callers that want to match future
        thread replies back to the posted message.
        """
        if not channel:
            logger.error(
                f"Cannot post {event_label}: target channel is not configured."
            )
            return False, None, None

        try:
            response = self.client.chat_postMessage(
                channel=channel,
                text=text,
                blocks=blocks,
            )
            if not response.get("ok"):
                logger.error(
                    f"Slack API returned non-ok for {event_label} "
                    f"(channel={channel}): {response.data}"
                )
                return False, None, None
            return True, response.get("channel"), response.get("ts")
        except SlackApiError as e:
            err = e.response.get("error") if e.response else str(e)
            logger.error(
                f"Slack API error posting {event_label} to channel "
                f"{channel}: {err}"
            )
            return False, None, None

    def _open_chat_for_review(self, review_id: int) -> tuple[str | None, int | None]:
        """
        Resolve the campaign chat space for this review — creating it on the
        creator's first submission, reusing it on every later one — and post
        the "new draft submitted" card into it so both sides see the draft
        land in the conversation they were already having.

        Returns `(brand_magic_link, chat_space_id)`. The URL is `None` — and
        the caller renders the Request Changes button without a `url` field —
        if PUBLIC_BASE_URL isn't configured. The button still works as a plain
        action button in that case, and the chat space is opened either way.
        The chat_space_id is returned alongside so the caller can persist the
        brand-workspace message ts for chat-reply threading.
        """
        try:
            from services import chat_service
            from utils.chat_tokens import make_invite_token

            space = chat_service.get_or_create_for_review(review_id)
            if space is None:
                return None, None
            try:
                chat_service.post_review_submission_event(
                    review_id, chat_space_id=space.id
                )
            except Exception as exc:
                logger.warning(
                    "Could not post review-submission card for review %s: %s",
                    review_id, exc,
                )
            if not Config.PUBLIC_BASE_URL:
                return None, space.id
            token = make_invite_token(chat_space_id=space.id, party="brand")
            url = f"{Config.PUBLIC_BASE_URL.rstrip('/')}/chat/invite/{token}"
            return url, space.id
        except Exception as exc:
            logger.warning("Could not open chat space for review: %s", exc)
            return None, None

    @staticmethod
    def _anchor_chat_space_to_brand_message(
        *, chat_space_id: int, channel: str | None, ts: str
    ) -> None:
        """
        Persist (brand_slack_channel, brand_slack_ts) on the chat space so
        future chat-reply notifications post as Slack thread replies under
        this brand-workspace review_submitted message.
        """
        from models.models import ChatSpace

        db = SessionLocal()
        try:
            space = db.query(ChatSpace).get(chat_space_id)
            if space is None:
                return
            if channel:
                space.brand_slack_channel = channel
            space.brand_slack_ts = ts
            db.commit()
        except Exception as exc:
            logger.warning(
                "Could not anchor chat_space %s to brand message ts=%s: %s",
                chat_space_id, ts, exc,
            )
        finally:
            db.close()

    def handle_event(self, payload: dict) -> bool:
        """Route an incoming webhook event to the appropriate handler."""
        event_type = payload.get("event")

        # Respect TEST_CAMPAIGN_NAME: drop webhooks for other campaigns.
        # product_created, campaign_setup_submitted and access_requested don't
        # carry a campaign (a product isn't tied to a campaign, a setup is
        # *creating* one, and an invite request comes before any account), so
        # exclude them from the filter or every one is silently dropped
        # whenever TEST_CAMPAIGN_NAME is set.
        test_campaign_name = Config.TEST_CAMPAIGN_NAME
        if test_campaign_name and event_type not in (
            "product_created", "campaign_setup_submitted", "access_requested",
        ):
            campaign_name = payload.get("campaign", {}).get("name")
            if campaign_name != test_campaign_name:
                logger.info(
                    f"Dropping webhook '{event_type}' for '{campaign_name}' "
                    f"(TEST_CAMPAIGN_NAME='{test_campaign_name}')"
                )
                return True

        if event_type == "access_requested":
            return self._handle_access_requested(payload)
        elif event_type == "product_created":
            return self._handle_product_created(payload)
        elif event_type == "campaign_setup_submitted":
            return self._handle_campaign_setup_submitted(payload)
        elif event_type == "review_submitted":
            return self._handle_review_submitted(payload)
        elif event_type == "video_links_submitted":
            return self._handle_video_links_submitted(payload)
        elif event_type == "views_updated":
            return self._run_checks(payload, ["milestones"])
        elif event_type == "deliverables_updated":
            return self._run_checks(payload, ["deliverables", "upload_followup"])
        elif event_type == "deadline_changed":
            return self._handle_deadline_changed(payload)
        elif event_type == "deadline_check":
            return self._run_checks(payload, ["deadline", "upload_followup"])
        elif event_type == "creator_updated":
            return self._run_checks(
                payload,
                ["milestones", "deliverables", "deadline", "upload_followup"],
            )
        elif event_type in ("campaign_ended", "campaign_completed", "campaign_archived"):
            return self._handle_campaign_ended(payload)
        else:
            logger.warning(f"Unknown webhook event type: {event_type}")
            return False

    # ------------------------------------------------------------------
    # Campaign lifecycle
    # ------------------------------------------------------------------
    def _handle_deadline_changed(self, payload: dict) -> bool:
        """
        A creator's deadline moved on the campaigns dashboard.

        The dashboard owns the date and fires this for every writer — an admin
        editing the row, a signed contract landing, or the bot applying a
        revision a creator agreed to — so this is the single place the team
        hears about it, whoever moved it.

        The ladder is also reset here, and that is the part that matters most.
        Rung dedup rows record only *that* a rung was sent, never for which
        deadline, so a creator chased to the second rung who then agrees a new
        date would sail past it in silence.
        """
        from services import chase_ladder
        from templates.slack_blocks import build_deadline_changed_blocks

        campaign = payload.get("campaign") or {}
        creator = payload.get("creator") or {}
        change = payload.get("change") or {}

        username = creator.get("username") or ""
        campaign_id = campaign.get("id") or ""
        if not username or not campaign_id:
            logger.warning(
                "deadline_changed missing username/campaign id: %r", payload,
            )
            return False

        cleared = chase_ladder.reset_for_new_deadline(campaign_id, username)

        try:
            blocks = build_deadline_changed_blocks(
                creator_username=username,
                campaign_name=campaign.get("name", ""),
                brand_name=campaign.get("brandName", ""),
                previous_deadline=creator.get("previousDeadline") or change.get("from"),
                new_deadline=creator.get("deadline") or change.get("to"),
                source=change.get("source", "admin"),
                actor=change.get("actor"),
                reason=change.get("reason"),
                ladder_reset=cleared > 0,
            )
            self.client.chat_postMessage(
                channel=Config.SLACK_CHANNEL_DEADLINES,
                text=(
                    f"Deadline changed for @{username}: "
                    f"{change.get('from') or '—'} → {change.get('to') or '—'}"
                ),
                blocks=blocks,
            )
        except Exception as exc:
            logger.exception("Failed to announce deadline change: %s", exc)
            return False

        logger.info(
            "Deadline changed for @%s on %s: %s -> %s (%s), %d chase row(s) cleared",
            username, campaign_id, change.get("from"), change.get("to"),
            change.get("source"), cleared,
        )
        return True

    def _handle_campaign_ended(self, payload: dict) -> bool:
        """Archive any chat spaces tied to a campaign that has ended."""
        try:
            from services.chat_service import archive_for_campaign

            campaign = payload.get("campaign") or {}
            archived = archive_for_campaign(
                campaign_slug=campaign.get("slug"),
                campaign_name=campaign.get("name"),
                brand_name=campaign.get("brandName") or campaign.get("brand_name"),
            )
            logger.info(
                "Archived %d chat space(s) for campaign=%s (slug=%s)",
                archived, campaign.get("name"), campaign.get("slug"),
            )
            return True
        except Exception as exc:
            logger.exception("Failed to archive chat spaces on campaign end: %s", exc)
            return False

    # ------------------------------------------------------------------
    # New product / new campaign — announced into the admin channels
    # (#new-products / #new-campaigns) so the internal team sees every
    # submission from one place. Fires for both brand-side submissions
    # (from the setup form / brand dashboard) and admin-side ones (from
    # the admin dashboard's "New campaign" button).
    # ------------------------------------------------------------------
    def _handle_access_requested(self, payload: dict) -> bool:
        """Someone asked for an invite on the website → #invite-requests."""
        try:
            email = (payload.get("email") or "").strip()
            blocks = build_access_requested_blocks(
                email=email,
                name=payload.get("name") or "",
                company=payload.get("company") or "",
                website=payload.get("website") or "",
                note=payload.get("note") or "",
                admin_url=_public_admin_url(),
            )
            ok, _channel, _ts = self._post_to_slack(
                channel=Config.SLACK_CHANNEL_INVITE_REQUESTS,
                text=f"New invite request: {email or '(no email)'}",
                blocks=blocks,
                event_label="access_requested",
            )
            if ok:
                logger.info(
                    "Invite request notification sent to %s: %s",
                    Config.SLACK_CHANNEL_INVITE_REQUESTS, email or "—",
                )
            return ok
        except Exception as exc:
            logger.exception("Failed to handle access_requested: %s", exc)
            return False

    def _handle_product_created(self, payload: dict) -> bool:
        try:
            product = payload.get("product") or {}
            product_name = (product.get("productName") or "").strip() or "(untitled)"
            brand_name = (payload.get("brandName") or "").strip()
            blocks = build_product_created_blocks(
                product=product,
                brand_name=brand_name,
                brand_code=payload.get("brandCode") or "",
                submitted_by_email=payload.get("submittedByEmail") or "",
            )
            fallback = (
                f"New product: {product_name}"
                + (f" — {brand_name}" if brand_name else "")
            )
            ok, _channel, _ts = self._post_to_slack(
                channel=Config.SLACK_CHANNEL_NEW_PRODUCTS,
                text=fallback,
                blocks=blocks,
                event_label="product_created",
            )
            if ok:
                logger.info(
                    "Product created notification sent to %s: %s (brand=%s)",
                    Config.SLACK_CHANNEL_NEW_PRODUCTS, product_name, brand_name or "—",
                )
            return ok
        except Exception as exc:
            logger.exception("Failed to handle product_created: %s", exc)
            return False

    def _handle_campaign_setup_submitted(self, payload: dict) -> bool:
        try:
            setup = payload.get("setup") or {}
            campaign_name = (setup.get("campaignName") or "").strip() or "(unnamed)"
            brand_name = (payload.get("brandName") or setup.get("brandName") or "").strip()
            blocks = build_campaign_setup_submitted_blocks(
                setup=setup,
                submitted_by=payload.get("submittedBy") or "brand",
                actor=payload.get("actor") or "",
                brand_name=brand_name,
                brand_code=payload.get("brandCode") or "",
                brand_product_name=payload.get("brandProductName") or "",
            )
            fallback = (
                f"New campaign: {campaign_name}"
                + (f" — {brand_name}" if brand_name else "")
            )
            ok, _channel, _ts = self._post_to_slack(
                channel=Config.SLACK_CHANNEL_NEW_CAMPAIGNS,
                text=fallback,
                blocks=blocks,
                event_label="campaign_setup_submitted",
            )
            if ok:
                logger.info(
                    "Campaign setup notification sent to %s: %s (brand=%s, via=%s)",
                    Config.SLACK_CHANNEL_NEW_CAMPAIGNS, campaign_name,
                    brand_name or "—", payload.get("submittedBy") or "brand",
                )
            return ok
        except Exception as exc:
            logger.exception("Failed to handle campaign_setup_submitted: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Existing handlers
    # ------------------------------------------------------------------
    def _handle_review_submitted(self, payload: dict) -> bool:
        """Handle when a creator submits a video for review."""
        try:
            campaign = payload.get("campaign", {})
            creator = payload.get("creator", {})
            review = payload.get("review", {})

            username = creator.get("username") or "Unknown"
            campaign_name = campaign.get("name") or "Unknown Campaign"
            brand_name = campaign.get("brandName") or campaign.get("brand_name") or ""
            video_link = review.get("videoLink") or review.get("video_link") or ""
            notes = review.get("notes", "") or ""
            links = submission_links.from_payload(creator)

            if not video_link:
                logger.warning(
                    f"review_submitted payload for @{username} on "
                    f"{campaign_name} has no videoLink field"
                )

            db = SessionLocal()
            try:
                submission = ReviewSubmission(
                    campaign_slug=campaign.get("slug"),
                    campaign_name=campaign_name,
                    brand_name=brand_name,
                    creator_username=username,
                    creator_email=creator.get("email"),
                    video_link=video_link,
                    notes=notes,
                    submit_posts_url=links.submit_posts_url,
                )
                db.add(submission)
                db.commit()
                review_id = submission.id
            finally:
                db.close()

            # Tell the creator their draft landed. They uploaded into a form
            # and otherwise hear nothing until the brand gets round to it, so
            # this is the receipt for that. Keyed on the review row's id: the
            # campaigns dashboard fires this webhook AND is polled as a safety
            # net, and the same submission genuinely arrives twice.
            creator_updates.review_submitted(
                username=username,
                email=creator.get("email"),
                campaign=campaign,
                dedup_key=f"review:{review_id}",
            )

            # Open (or reuse) the campaign chat space NOW so the brand's magic
            # link can be baked into the Request Changes button, and so the
            # submission card lands in the chat as the draft arrives. The
            # button uses both `url` and `action_id`: clicking it opens the
            # chat in the brand's browser AND fires our backend handler, which
            # records the decision + emails the creator.
            brand_chat_url, chat_space_id = self._open_chat_for_review(review_id)

            # Cache the creator's two submission pages on the space so the
            # chat can point them at the right one without asking the
            # campaigns API again. Best-effort — a chat that can't resolve
            # a URL simply shows no next step.
            if chat_space_id and links:
                submission_links.remember(chat_space_id, links)

            # The admin (#content-reviews) copy gets an "Open as Admin" button
            # into the admin side of the same chat space instead of a Request
            # Changes button — the INFLUENCE team enters as admins, not the
            # brand.
            admin_chat_url = None
            if Config.PUBLIC_BASE_URL and chat_space_id:
                admin_chat_url = (
                    f"{Config.PUBLIC_BASE_URL.rstrip('/')}/admin/chats/{chat_space_id}"
                )

            admin_blocks = build_review_submitted_blocks(
                creator_username=username,
                campaign_name=campaign_name,
                brand_name=brand_name,
                video_link=video_link,
                notes=notes,
                review_id=review_id,
                show_meta=True,
                admin_chat_url=admin_chat_url,
                # INFLUENCE workspace only — see bot/actions.handle_review_ignore.
                include_ignore=True,
            )
            text = f"New review submitted by @{username} for {campaign_name}"

            ok, resolved_channel, ts = self._post_to_slack(
                channel=Config.SLACK_CHANNEL_REVIEWS,
                text=text,
                blocks=admin_blocks,
                event_label="review_submitted",
            )

            if ok and ts:
                db = SessionLocal()
                try:
                    row = db.query(ReviewSubmission).get(review_id)
                    if row is not None:
                        row.slack_channel = resolved_channel
                        row.slack_ts = ts
                        db.commit()
                finally:
                    db.close()

            # Mirror to the brand's own workspace with the same Request
            # Changes button (URL-baked). The first click (admin or brand)
            # wins via the DB-level "already decided" guard in bot/actions.py.
            brand_blocks = build_review_submitted_blocks(
                creator_username=username,
                campaign_name=campaign_name,
                brand_name=brand_name,
                video_link=video_link,
                notes=notes,
                review_id=review_id,
                show_meta=False,
                chat_url=brand_chat_url,
            )
            brand_channel, brand_ts = post_to_brand_workspace(
                brand_name, text, brand_blocks
            )

            # Anchor chat-reply notifications to this review_submitted message
            # in the brand workspace so each chat reply lands as a thread
            # reply under it (instead of a top-level message). On reuse, the
            # chat space "moves" to the newest review's brand-workspace post.
            if chat_space_id and brand_ts:
                self._anchor_chat_space_to_brand_message(
                    chat_space_id=chat_space_id,
                    channel=brand_channel,
                    ts=brand_ts,
                )

            if ok:
                logger.info(
                    f"Review submitted notification sent to "
                    f"{Config.SLACK_CHANNEL_REVIEWS}: "
                    f"@{username} for {campaign_name} "
                    f"(review_id={review_id}, link={video_link or 'none'})"
                )
            return ok

        except Exception as e:
            logger.exception(f"Failed to handle review_submitted: {e}")
            return False

    def _handle_video_links_submitted(self, payload: dict) -> bool:
        """Handle when a creator submits video links (posted content)."""
        try:
            campaign = payload.get("campaign", {})
            creator = payload.get("creator", {})
            video = payload.get("video", {})

            username = creator.get("username") or "Unknown"
            campaign_name = campaign.get("name") or "Unknown Campaign"

            links = []
            for platform in ("instagram", "tiktok", "youtube"):
                url = video.get(platform)
                if url:
                    links.append({"platform": platform, "url": url})

            if not links:
                logger.warning(
                    f"video_links_submitted payload for @{username} on "
                    f"{campaign_name} contains no platform URLs"
                )

            brand_name = campaign.get("brandName") or campaign.get("brand_name") or ""
            video_title = video.get("title", "")

            # Close the loop in the chat: the approval notice said "post it,
            # then add your links", and this is the other half. It's also
            # what retires that step for the creator.
            self._record_posts_in_chat(
                campaign_slug=campaign.get("slug"),
                username=username,
                creator=creator,
                video=video,
                platforms=[link["platform"] for link in links],
                video_title=video_title,
            )

            # Same receipt logic as a draft submission: confirm the live link
            # reached us and that tracking is now our job, not theirs. Keyed on
            # the video id (falling back to the first URL) so a redelivery of
            # this webhook doesn't thank them twice for the same post.
            primary_url = links[0]["url"] if links else None
            creator_updates.post_submitted(
                username=username,
                email=creator.get("email"),
                campaign=campaign,
                post_url=primary_url,
                dedup_key=f"post:{video.get('id') or primary_url or video_title}",
            )

            admin_blocks = build_video_links_submitted_blocks(
                creator_username=username,
                campaign_name=campaign_name,
                brand_name=brand_name,
                video_title=video_title,
                links=links,
                show_meta=True,
            )
            text = f"Video links submitted by @{username} for {campaign_name}"

            ok, _channel, _ts = self._post_to_slack(
                channel=Config.SLACK_CHANNEL_UPLOADS,
                text=text,
                blocks=admin_blocks,
                event_label="video_links_submitted",
            )

            # Mirror to the brand's own workspace (no Brand/Campaign rows
            # there — the workspace itself identifies the brand).
            brand_blocks = build_video_links_submitted_blocks(
                creator_username=username,
                campaign_name=campaign_name,
                brand_name=brand_name,
                video_title=video_title,
                links=links,
                show_meta=False,
            )
            post_to_brand_workspace(brand_name, text, brand_blocks)

            if ok:
                logger.info(
                    f"Video links submitted notification sent to "
                    f"{Config.SLACK_CHANNEL_UPLOADS}: "
                    f"@{username} for {campaign_name} "
                    f"(platforms={[l['platform'] for l in links]})"
                )
            return ok

        except Exception as e:
            logger.exception(f"Failed to handle video_links_submitted: {e}")
            return False

    def _record_posts_in_chat(
        self,
        *,
        campaign_slug,
        username: str,
        creator: dict,
        video: dict,
        platforms: list,
        video_title: str,
    ) -> None:
        """
        Post the "live post links added" notice into the creator's chat, and
        refresh the cached submission links while we have them.

        Entirely best-effort: this is a notification handler, and a chat
        that can't be found or written to must not fail the Slack posts
        that are this handler's actual job.
        """
        try:
            from services import chat_service

            space = chat_service.find_for_campaign_creator(
                campaign_slug=campaign_slug, creator_username=username
            )
            if space is None or space.status == "archived":
                return
            links = submission_links.from_payload(creator)
            if links:
                submission_links.remember(space.id, links)
            chat_service.post_posts_submitted_event(
                chat_space_id=space.id,
                platforms=platforms,
                video_title=video_title,
                video_id=str(video.get("id") or ""),
            )
            # This webhook is the only thing that moves the post-links
            # count, so it's the one place worth re-reading it. Doing it
            # here keeps the chat's render path off the network, and
            # corrects any space whose cached number predates the links
            # that just arrived.
            submission_links.refresh_progress(space)
        except Exception as exc:
            logger.warning(
                "Could not record post links in chat for @%s: %s", username, exc
            )

    # ------------------------------------------------------------------
    # Live-data handlers
    # ------------------------------------------------------------------
    def _run_checks(self, payload: dict, checks: list[str]) -> bool:
        """Run the named per-creator scheduler checks against the payload."""
        if self.scheduler is None:
            logger.error("No scheduler wired into WebhookHandler; cannot run checks")
            return False

        creator = self._flatten_creator(payload)
        if not creator.get("username") or not creator.get("campaign_id"):
            logger.warning(
                f"Live-data webhook missing username/campaign_id: {payload!r}"
            )
            return False

        try:
            if "milestones" in checks:
                self.scheduler.check_milestones_for(creator)
            if "deliverables" in checks:
                self.scheduler.check_deliverables_complete_for(creator)
            if "deadline" in checks:
                self.scheduler.check_deadline_reminder_for(creator)
            if "upload_followup" in checks:
                self.scheduler.check_upload_followup_for(creator)
            return True
        except Exception as e:
            logger.error(
                f"Failed running {checks} for @{creator.get('username')}: {e}"
            )
            return False

    @staticmethod
    def _flatten_creator(payload: dict) -> dict:
        """Normalize a webhook payload into the scheduler's flat creator dict."""
        campaign = payload.get("campaign", {}) or {}
        creator = payload.get("creator", {}) or {}
        return {
            **creator,
            "campaign_id": campaign.get("id", ""),
            "campaign_name": campaign.get("name", ""),
            "brand_name": campaign.get("brandName", ""),
            "campaign_slug": campaign.get("slug", ""),
        }
