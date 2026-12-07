import unittest

from subscription_diagnostics import classify_plan, detect_membership, detect_subscription, diagnose


class SubscriptionDiagnosticsTests(unittest.TestCase):
    def test_plan_labels(self):
        for label, expected in (
            ("Google AI Plus (400 GB)", "AI_PLUS"),
            ("Google AI Pro (2 TB)", "AI_PRO"),
            ("Google AI Ultra (30 TB)", "AI_ULTRA"),
            ("Google One Premium (2 TB)", "GOOGLE_ONE_STORAGE"),
            (" Google AI PRO ", "AI_PRO"),
            ("2 TB", "UNKNOWN"),
            ("Upgrade to Google AI Ultra", "UNKNOWN"),
            ("Google AI Pro free trial offer", "UNKNOWN"),
            ("", "UNKNOWN"),
        ):
            with self.subTest(label=label):
                self.assertEqual(classify_plan(label), expected)

    def test_missing_evidence_not_free(self):
        self.assertEqual(detect_membership("Google AI Pro"), "UNKNOWN")
        self.assertEqual(detect_membership("", current_plan_verified=True), "UNKNOWN")
        self.assertEqual(detect_membership("", current_plan_verified=True,
                                           no_membership_verified=True), "FREE")
        self.assertEqual(detect_membership("Google AI Pro", current_plan_verified=True,
                                           no_membership_verified=True), "UNKNOWN")

    def test_subscription_evidence_required(self):
        self.assertEqual(detect_subscription("Google AI Pro", state="ACTIVE"),
                         ("UNKNOWN", "UNKNOWN"))
        self.assertEqual(detect_subscription("", state="ACTIVE", same_account_verified=True),
                         ("UNKNOWN", "UNKNOWN"))
        self.assertEqual(detect_subscription("Google AI Pro", state="NONE", same_account_verified=True),
                         ("UNKNOWN", "UNKNOWN"))

    def test_matching_subscription(self):
        for state in ("ACTIVE", "CANCELLED_ACTIVE"):
            result = diagnose(membership_label="Google AI Pro", subscription_label="Google AI Pro",
                              membership_verified=True, same_account_verified=True, play_state=state)
            self.assertEqual(result.relationship, "MATCHING_OWNED_PLAY_SUBSCRIPTION")
            self.assertIsNone(result.upgrade_eligible)
            self.assertIsNone(result.proration_eligible)

    def test_no_owned_play_subscription(self):
        result = diagnose(membership_label="Google AI Pro", membership_verified=True,
                          same_account_verified=True, play_state="NONE")
        self.assertEqual(result.relationship, "NO_OWNED_PLAY_SUBSCRIPTION")
        self.assertEqual(result.membership_plan, "AI_PRO")

    def test_different_plan(self):
        result = diagnose(membership_label="Google AI Ultra", subscription_label="Google AI Pro",
                          membership_verified=True, same_account_verified=True, play_state="ACTIVE")
        self.assertEqual(result.relationship, "DIFFERENT_PLAY_PLAN")

    def test_expired_or_unknown_plan_does_not_match(self):
        for label, state in (("Google AI Pro", "EXPIRED"), ("2 TB", "ACTIVE"),
                             ("Google AI Pro", "PENDING")):
            result = diagnose(membership_label="Google AI Pro", subscription_label=label,
                              membership_verified=True, same_account_verified=True, play_state=state)
            self.assertEqual(result.relationship, "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
