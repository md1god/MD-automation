import unittest

from run_worker import model_ids, response_text


class WorkerParsingTests(unittest.TestCase):
    def test_model_ids_strips_opencode_prefix_and_deduplicates(self):
        payload = {"data": [{"id": "opencode/qwen3.5-plus"}, {"id": "qwen3.5-plus"}, {"id": "glm-5"}]}
        self.assertEqual(model_ids(payload), ["qwen3.5-plus", "glm-5"])

    def test_model_ids_prioritizes_chat_compatible_families(self):
        payload = {"data": [{"id": "claude-opus-5"}, {"id": "qwen3.6-plus"}, {"id": "glm-5.1"}]}
        self.assertEqual(model_ids(payload), ["qwen3.6-plus", "glm-5.1", "claude-opus-5"])

    def test_response_text_supports_plain_content(self):
        payload = {"choices": [{"message": {"content": "نتيجة قابلة للمراجعة"}}]}
        self.assertEqual(response_text(payload), "نتيجة قابلة للمراجعة")

    def test_response_text_supports_content_blocks(self):
        payload = {"choices": [{"message": {"content": [{"type": "text", "text": "جزء أول"}, {"type": "text", "text": "جزء ثان"}]}}]}
        self.assertEqual(response_text(payload), "جزء أول\nجزء ثان")

    def test_empty_response_is_rejected(self):
        self.assertEqual(response_text({"choices": [{"message": {"content": ""}}]}), "")


if __name__ == "__main__":
    unittest.main()
