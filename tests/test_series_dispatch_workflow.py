from pathlib import Path
import unittest


class SeriesDispatchWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "phase3-production.yml").read_text(encoding="utf-8")

    def test_accepts_opshub_produce_series_dispatch(self):
        self.assertIn("types: [opshub.produce, opshub.run, opshub.synthetic_test]", self.text)
        self.assertNotIn("github.event.client_payload.synthetic == true", self.text)
        self.assertIn("github.event_name == 'repository_dispatch'", self.text)

    def test_repository_dispatch_stays_synthetic(self):
        self.assertIn(
            "SYNTHETIC: ${{ github.event_name == 'workflow_dispatch' && inputs.synthetic == false && 'false' || 'true' }}",
            self.text,
        )
        self.assertNotIn("github.event.client_payload.synthetic != true", self.text)


if __name__ == "__main__":
    unittest.main()
