import unittest
from unittest.mock import patch

from app import ChatRequest, chat_endpoint, generate_from_markdown


class MarkdownAssistantReplyTests(unittest.TestCase):
    def test_greeting_gets_a_natural_reply(self):
        reply = generate_from_markdown("Hello!")

        self.assertIn("Hi there!", reply)
        self.assertNotIn("[profile.md]", reply)

    def test_casual_conversation_is_not_treated_as_a_missing_fact(self):
        self.assertIn("portfolio assistant", generate_from_markdown("How are you?"))
        self.assertIn("You're welcome!", generate_from_markdown("Thanks!"))

    def test_skills_question_gets_a_concise_dataset_answer(self):
        reply = generate_from_markdown("What technologies does Derrick work with?")

        self.assertIn("Derrick's listed technical skills include:", reply)
        self.assertIn("React", reply)
        self.assertNotIn("[profile.md]", reply)
        self.assertNotIn("Education", reply)

    def test_specific_project_technology_question_is_narrowly_answered(self):
        reply = generate_from_markdown("What technologies were used in ShambaLink?")

        self.assertIn("ShambaLink Website", reply)
        self.assertIn("HTML, CSS, JavaScript", reply)
        self.assertNotIn("E Katale", reply)
        self.assertNotIn("**", reply)

    def test_general_projects_question_gets_a_short_project_list(self):
        reply = generate_from_markdown("Tell me about Derrick's projects.")

        self.assertIn("ShambaLink Website", reply)
        self.assertIn("Daily Planner App", reply)
        self.assertNotIn("[projects.md]", reply)

    def test_contact_question_returns_the_requested_detail(self):
        reply = generate_from_markdown("What is Derrick's email?")

        self.assertIn("ddickensomoding@gmail.com", reply)
        self.assertNotIn("[resume.md]", reply)

    def test_general_ict_question_uses_the_faq(self):
        reply = generate_from_markdown("What is an API?")

        self.assertIn("An API is a defined way for software components to communicate.", reply)
        self.assertNotIn("[ict_faq_and_advice.md]", reply)

    def test_chat_endpoint_uses_direct_fallback_when_providers_are_unavailable(self):
        with (
            patch("app.openrouter_client", None),
            patch("app.gemini_client", None),
            patch("app.supabase", None),
        ):
            response = chat_endpoint(ChatRequest(message="Hello!"))

        self.assertIn("Hi there!", response.reply)
        self.assertTrue(response.thread_id)

    def test_undocumented_education_detail_is_not_guessed(self):
        reply = generate_from_markdown("When did Derrick graduate?")

        self.assertIn("does not specify", reply)


if __name__ == "__main__":
    unittest.main()
