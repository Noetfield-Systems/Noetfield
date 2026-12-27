/** POST /api/intake — platform DB (source of truth) + Telegram ops + Discord ops + Resend archive. */

const { CANONICAL, emailConfigured, sendIntakeEmails, opsBodyText } = require("./_lib/intake-email");
const { isTestIntake, ensureTestMetadata } = require("./_lib/intake-test");
const { sendIntakeTelegram, telegramConfigured, telegramPathOk } = require("./_lib/intake-telegram");
const { sendIntakeDiscord, discordConfigured, discordPathOk } = require("./_lib/notify-discord");

function randomIntakeId() {
  const hex = Array.from({ length: 12 }, function () {
    return Math.floor(Math.random() * 16).toString(16);
  }).join("");
  return "INT-" + hex.toUpperCase();
}

function cors(res) {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type, Accept");
}

module.exports = async function handler(req, res) {
  cors(res);

  if (req.method === "OPTIONS") {
    return res.status(204).end();
  }
  if (req.method !== "POST") {
    return res.status(405).json({ detail: "Method not allowed" });
  }

  const body = ensureTestMetadata(req.body || {});
  if (!body.request_id) body.request_id = "RID-WWW-" + crypto.randomUUID().toUpperCase();
  // Single durable target. Never fall back to another database after an ambiguous write.
  const crmBase = (process.env.CRM_INTAKE_BASE || "https://crm-ingest.noetfield.com").replace(/\/$/, "");
  let platformData = null;
  let platformOk = false;
  let platformHttpStatus = null;
  let platformFetchErrorClass = null;
  let platformErrorCode = null;

  try {
    const forward = await fetch(crmBase + "/api/intake", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    });
    platformHttpStatus = forward.status;
    platformData = await forward.json().catch(function () {
      return {};
    });
    platformOk = forward.ok;
    if (platformData && typeof platformData === "object") {
      const code = platformData.error_code || platformData.code || platformData.reason_code;
      if (typeof code === "string" && /^[A-Za-z0-9_:-]{1,80}$/.test(code)) {
        platformErrorCode = code;
      }
    }
  } catch (err) {
    platformFetchErrorClass = err && err.name ? String(err.name).slice(0, 48) : "fetch_error";
    console.error("platform_intake_forward_failed", platformFetchErrorClass);
  }
  if (platformHttpStatus === 409 || platformHttpStatus === 422) {
    return res.status(platformHttpStatus).json({detail: platformHttpStatus === 409 ? "Intake request ID was already used for a different submission" : "Invalid intake fields", request_id: body.request_id, error_code: platformHttpStatus === 409 ? "INTAKE_REQUEST_CONFLICT" : "INTAKE_INVALID_FIELDS", intake_persisted: false, submission_state: "REJECTED"});
  }

  // Only a Platform-acknowledged stored record is a durable intake.
  // Telegram/email fallback is operational notification, NOT a Company OS
  // workstream or a persisted record. In particular never mint a fake intake_id.
  const platformPersisted = Boolean(
    platformOk && platformData && platformData.intake_persisted === true &&
    platformData.record_provenance === "cloudflare-d1-crm" &&
    (isTestIntake(body) || platformData.receipt_scope !== "synthetic-fixture") &&
    platformData.request_id === String(body.request_id).toUpperCase() &&
    typeof platformData.intake_id === "string" && /^INT-[A-Za-z0-9-]{6,80}$/.test(platformData.intake_id)
  );
  if (isTestIntake(body)) {
    // A synthetic receipt never emits Telegram, Discord, or email, and older
    // CRM records/notification-only acknowledgements cannot pass this gate.
    const isolated = platformPersisted && platformData.intake_kind === "test" &&
      platformData.receipt_scope === "synthetic-fixture" && platformData.fixture_contract === "isolated-v1";
    if (!isolated) return res.status(503).json({
      request_id: body.request_id, intake_kind: "test", intake_persisted: false,
      submission_state: "NOT_DELIVERED", detail: "Isolated synthetic fixture receipt unavailable",
      telegram_delivered: false, discord_delivered: false, email_delivered: false,
    });
    return res.status(200).json({
      ...platformData, intake_persisted: true, submission_state: "PERSISTED",
      telegram_skipped_probe: true, telegram_mode: "receipt_only", telegram_delivered: false,
      discord_delivered: false, email_delivered: false, email_ack: false,
    });
  }
  const intakeId = platformPersisted ? platformData.intake_id : randomIntakeId();
  const deduped = Boolean(platformPersisted && platformData.deduped);
  let telegramResult = { ok: false, configured: telegramConfigured() };
  try {
    telegramResult = await sendIntakeTelegram(body, intakeId, { deduped: deduped });
  } catch (err) {
    console.error("intake_telegram_failed", err && err.message ? err.message : err);
  }

  // Additive ops channel: Discord never gates the response — Telegram stays the delivery decider.
  let discordResult = { ok: false, configured: discordConfigured() };
  try {
    discordResult = await sendIntakeDiscord(body, intakeId, { deduped: deduped });
  } catch (err) {
    console.error("intake_discord_failed", err && err.message ? err.message : err);
  }

  const telegramDelivered = telegramPathOk(telegramResult);
  const intakeKind = isTestIntake(body) ? "test" : "lead";
  const notifyExtras = {
    telegram_delivered: telegramDelivered,
    telegram_mode: telegramResult.telegram_mode || (telegramResult.ok ? "sent" : "none"),
    discord_delivered: discordPathOk(discordResult),
    discord_mode: discordResult.discord_mode || (discordResult.configured ? "failed" : "none"),
    intake_kind: intakeKind,
    deduped: deduped,
  };
  if (intakeKind === "test") {
    notifyExtras.telegram_skipped_probe = Boolean(telegramResult.telegram_skipped_probe);
    notifyExtras.intake_persisted = platformPersisted;
    notifyExtras.dedupe_checked = deduped;
    notifyExtras.platform_http_status = platformHttpStatus;
    notifyExtras.platform_response_ok = platformOk;
    notifyExtras.platform_response_intake_id_present = Boolean(
      platformData && typeof platformData.intake_id === "string" && platformData.intake_id
    );
    notifyExtras.platform_response_state =
      platformData && typeof platformData.submission_state === "string"
        ? platformData.submission_state.slice(0, 48)
        : null;
    notifyExtras.platform_response_persisted =
      platformData && typeof platformData.intake_persisted === "boolean"
        ? platformData.intake_persisted
        : null;
    notifyExtras.platform_error_code = platformErrorCode;
    notifyExtras.platform_fetch_error_class = platformFetchErrorClass;
    notifyExtras.platform_response_keys =
      platformData && typeof platformData === "object"
        ? Object.keys(platformData).slice(0, 16).sort()
        : [];
  }

  let emailResult = { ops: false, ack: false, configured: emailConfigured() };
  try {
    if (!deduped) emailResult = await sendIntakeEmails(body, { intakeId: intakeId, rid: body.request_id || null });
  } catch (err) {
    console.error("intake_email_archive_failed", err && err.message ? err.message : err);
  }

  if (platformPersisted) {
    return res.status(200).json({
      ...platformData,
      ...notifyExtras,
      intake_persisted: true,
      record_provenance: (platformData && platformData.record_provenance) || "platform-api-persisted",
      submission_state: "PERSISTED",
      email_delivered: emailResult.ops,
      email_ack: emailResult.ack,
    });
  }

  if (telegramDelivered) {
    return res.status(202).json({
      notification_reference: intakeId,
      request_id: body.request_id || null,
      message: "Operations notified on Telegram; database persistence not confirmed",
      ...notifyExtras,
      intake_persisted: false,
      submission_state: "NOTIFIED_NOT_PERSISTED",
      email_delivered: emailResult.ops,
      email_ack: emailResult.ack,
    });
  }

  if (emailResult.ops) {
    return res.status(202).json({
      notification_reference: intakeId,
      request_id: body.request_id || null,
      message: "Operations notified by email; database persistence not confirmed",
      ...notifyExtras,
      intake_persisted: false,
      submission_state: "NOTIFIED_NOT_PERSISTED",
      telegram_delivered: false,
      email_delivered: true,
      email_ack: emailResult.ack,
    });
  }

  const mailSubject =
    "[vector:" + (body.vector || "web-intake") + "] Noetfield — Intake fallback (" + intakeId + ")";
  const mailBody = opsBodyText(body, intakeId);

  return res.status(502).json({
    detail:
      "Intake unavailable — platform record failed and ops notify did not deliver. Use /contact/ or email operations@noetfield.com with your Request ID.",
    notification_reference: intakeId,
    intake_persisted: false,
    submission_state: "NOT_DELIVERED",
    telegram_delivered: false,
    email_delivered: false,
    mailto: "mailto:" + CANONICAL + "?subject=" + encodeURIComponent(mailSubject) + "&body=" + encodeURIComponent(mailBody),
    www_email_configured: emailResult.configured,
    www_telegram_configured: telegramResult.configured,
    www_discord_configured: discordResult.configured,
  });
};
