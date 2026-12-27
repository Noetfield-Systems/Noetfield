/** GET /api/intake/health — platform status + www Telegram/Resend delivery readiness. */

const { CANONICAL, emailConfigured } = require("../_lib/intake-email");
const { telegramConfigured } = require("../_lib/intake-telegram");

function deliveryMode(telegram, email) {
  if (email) return "resend";
  if (telegram) return "telegram";
  return "unconfigured";
}

module.exports = async function handler(req, res) {
  res.setHeader("Access-Control-Allow-Origin", "*");

  if (req.method !== "GET") {
    return res.status(405).json({ detail: "Method not allowed" });
  }

  const platformBase = (process.env.CRM_INTAKE_BASE || "https://crm-ingest.noetfield.com").replace(/\/$/, "");
  let platform = {};
  let platformReachable = false;
  try {
    const r = await fetch(platformBase + "/health", {
      headers: { Accept: "application/json" },
    });
    if (r.ok) {
      platform = await r.json().catch(function () {
        return {};
      });
      platformReachable = true;
    } else {
      platform = { enabled: false };
    }
  } catch (_) {
    platform = { enabled: false };
  }

  const wwwTelegram = telegramConfigured();
  const wwwEmail = emailConfigured();
  const platformEnabled = platform.enabled === true || platform.ok === true;
  const intakeReady = platformEnabled || wwwTelegram || wwwEmail || Boolean(platform.ops_email_configured);

  return res.status(200).json({
    enabled: intakeReady,
    intake_email: CANONICAL,
    storage: platform.database || platform.storage || (platformEnabled ? "cloudflare-d1" : wwwTelegram ? "www-telegram" : "www-proxy"),
    ops_webhook_configured: Boolean(platform.ops_webhook_configured),
    ops_telegram_configured: wwwTelegram,
    ops_email_configured: wwwEmail || Boolean(platform.ops_email_configured),
    www_email_configured: wwwEmail,
    www_telegram_configured: wwwTelegram,
    platform_intake_enabled: platformEnabled,
    auto_ack_enabled: (process.env.INTAKE_AUTO_ACK_ENABLED || "true").toLowerCase() !== "false",
    platform_reachable: platformReachable,
    delivery_mode: deliveryMode(wwwTelegram, wwwEmail),
  });
};
