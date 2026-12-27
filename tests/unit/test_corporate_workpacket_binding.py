"""Offline regression of the paid-case to immutable WorkPacket binding."""
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from noetfield_governance import corporate_workpacket as wp


def paid():
    return {
        "source_intake_id": "INT-ABCDEF123456",
        "engine": "COMPANY_OS",
        "scope_ref": "SOW-001",
        "session_id": "cs_live_original",
        "payment_event_id": "evt_original",
    }


def workpacket():
    p = paid()
    return {
        "source_intake_id": p["source_intake_id"], "engine": p["engine"],
        "scope_ref": p["scope_ref"], "payment_session_id": p["session_id"],
        "payment_event_id": p["payment_event_id"], "state": "VERIFIED",
        "artifact_url": "https://docs.noetfield.com/verified/artifact",
        "accepted_artifact": "https://docs.noetfield.com/verified/artifact",
        "verifier_receipt_url": "https://verify.noetfield.com/receipt",
        "receipt_id": uuid4(),
    }


class WorkpacketBindingTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_binding(self):
        wp._require_workpacket_binding(workpacket(), paid(), "CONFLICT")

    def test_missing_and_blank_binding_fails_closed(self):
        for field in paid():
            for missing in (None, "", "   "):
                with self.subTest(field=field, missing=missing):
                    current = paid()
                    current[field] = missing
                    with self.assertRaisesRegex(wp.WorkPacketError, "^CONFLICT$"):
                        wp._require_workpacket_binding(workpacket(), current, "CONFLICT")

    async def test_actual_delivery_gate_rejects_all_five_changed_bindings(self):
        row = workpacket()
        db = AsyncMock()
        db.fetchrow.return_value = row
        for field in paid():
            with self.subTest(field=field):
                current = paid()
                current[field] += "-changed"
                with patch.object(wp.asyncpg, "connect", AsyncMock(return_value=db)), \
                     patch.object(wp, "_database_url", return_value="postgresql://unused"), \
                     patch.object(wp, "prepare_workpackets", AsyncMock()), \
                     patch.object(wp, "_paid_row", AsyncMock()), \
                     patch.object(wp, "validate_paid_case", return_value=current):
                    with self.assertRaisesRegex(wp.WorkPacketError, "^CURRENT_LIVE_PAYMENT_REQUIRED$"):
                        await wp.check_accepted_delivery(object(), deal_id=str(uuid4()),
                            delivery_evidence=row["artifact_url"], acceptance_url="")

    async def test_actual_delivery_gate_accepts_exact_binding_without_writes(self):
        row = workpacket()
        db = AsyncMock()
        db.fetchrow.return_value = row
        with patch.object(wp.asyncpg, "connect", AsyncMock(return_value=db)), \
             patch.object(wp, "_database_url", return_value="postgresql://unused"), \
             patch.object(wp, "prepare_workpackets", AsyncMock()), \
             patch.object(wp, "_paid_row", AsyncMock()), \
             patch.object(wp, "validate_paid_case", return_value=paid()):
            artifact, receipt = await wp.check_accepted_delivery(object(),
                deal_id=str(uuid4()), delivery_evidence=row["artifact_url"], acceptance_url="")
        self.assertEqual(artifact, row["artifact_url"])
        self.assertTrue(receipt.endswith(str(row["receipt_id"])))
        self.assertIn("a.deal_id=w.deal_id",db.fetchrow.call_args.args[0])
        db.execute.assert_not_awaited()
        db.close.assert_awaited_once()
