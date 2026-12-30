import importlib
import io
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import app
import ingest
from app import (
    ChatRequest,
    build_system_instructions,
    chat_endpoint,
    clean_chat_reply,
    format_retrieved_chunk,
    generate_from_markdown,
    generate_with_gemini,
    generate_with_openrouter,
    health_check,
    load_markdown_sections,
    looks_like_raw_dump,
    retrieve_local_context,
    retrieve_portfolio_context,
    retrieve_supabase_hybrid_context,
)


class MarkdownAssistantReplyTests(unittest.TestCase):
    def test_greeting_gets_a_natural_reply(self):
        reply = generate_from_markdown("Hello!")

        self.assertIn("Hi there!", reply)
        self.assertNotIn("[profile.md]", reply)

    def test_casual_conversation_is_not_treated_as_a_missing_fact(self):
        self.assertIn("portfolio assistant", generate_from_markdown("How are you?"))
        self.assertIn("You're welcome!", generate_from_markdown("Thanks!"))

    def test_vague_help_request_gets_a_positive_invitation(self):
        reply = generate_from_markdown("Can you help me?")

        self.assertIn("Absolutely!", reply)
        self.assertIn("What would you like to work on?", reply)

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

    def test_specific_project_database_question_does_not_guess(self):
        reply = generate_from_markdown("What database does the Daily Planner App use?")

        self.assertIn("does not specify", reply)
        self.assertNotIn("timetable", reply)

    def test_specific_project_database_question_returns_documented_database(self):
        reply = generate_from_markdown("What database does the RIMA East Africa Management System use?")

        self.assertIn("RIMA East Africa Management System", reply)
        self.assertIn("MariaDB/MySQL", reply)

    def test_synced_skills_and_projects_are_searchable_offline(self):
        projects_reply = generate_from_markdown("Tell me about Derrick's projects.")
        self.assertIn("RIMA East Africa Management System", projects_reply)
        self.assertIn("Busiime Seed Sec Sch Website", projects_reply)

        skills_reply = generate_from_markdown("Does Derrick know MariaDB and phpMyAdmin?")
        self.assertIn("MariaDB/MySQL", skills_reply)
        self.assertIn("phpMyAdmin", skills_reply)

    def test_general_projects_question_gets_a_short_project_list(self):
        reply = generate_from_markdown("Tell me about Derrick's projects.")

        self.assertIn("ShambaLink Website", reply)
        self.assertIn("Daily Planner App", reply)
        self.assertNotIn("[projects.md]", reply)

    def test_contact_question_returns_the_requested_detail(self):
        reply = generate_from_markdown("What is Derrick's email?")

        self.assertIn("ddickensomoding@gmail.com", reply)
        self.assertNotIn("[resume.md]", reply)

    def test_whatsapp_question_returns_the_whatsapp_link(self):
        reply = generate_from_markdown("How can I contact Derrick on WhatsApp?")

        self.assertIn("https://wa.me/256742258343", reply)

    def test_collaboration_intent_asks_for_details(self):
        reply = generate_from_markdown("I want to collaborate with Derrick.")

        self.assertIn("name, email address", reply)
        self.assertNotIn("You can reach Derrick here", reply)

    def test_location_question_returns_the_documented_location(self):
        reply = generate_from_markdown("Where is Derrick based?")

        self.assertIn("Uganda", reply)
        self.assertNotIn("API", reply)

    def test_java_question_does_not_match_javascript(self):
        reply = generate_from_markdown("What does Derrick know about Java?")

        self.assertIn("Java, Kotlin", reply)
        self.assertNotIn("JavaScript", reply)

    def test_general_ict_question_uses_the_faq(self):
        reply = generate_from_markdown("What is an API?")

        self.assertIn("An API is a defined way for software components to communicate.", reply)
        self.assertNotIn("[ict_faq_and_advice.md]", reply)

    def test_project_planning_question_returns_a_practical_workflow(self):
        reply = generate_from_markdown("Help me plan a software project.")

        self.assertIn("target users", reply)
        self.assertIn("functional and non-functional requirements", reply)
        self.assertIn("testing", reply)
        self.assertIn("Exact costs and timelines", reply)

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

    def test_explicit_questions_are_politely_refused_offline(self):
        for question in (
            "What is sex education?",
            "Explain sex-ed to me",
            "Tell me about sexual topics",
            "Write an erotic story",
            "Share some NSFW content",
            "Explain pornography",
            "Show me nude photos",
            "I want adult content",
            "Give explicit details",
        ):
            with self.subTest(question=question):
                reply = generate_from_markdown(question)
                self.assertEqual(reply, app.EXPLICIT_CONTENT_REFUSAL)
                self.assertIn("I can't assist with sexual or explicit topics", reply)
                self.assertNotIn("Derrick's portfolio", reply)

    def test_explicit_questions_bypass_providers_and_are_refused(self):
        for question in ("What is sex education?", "Write an erotic story", "Give me NSFW jokes"):
            with self.subTest(question=question):
                with (
                    patch("app.gemini_client", object()),
                    patch("app.openrouter_client", object()),
                    patch("app.generate_with_gemini") as gemini,
                    patch("app.generate_with_openrouter") as openrouter,
                ):
                    response = chat_endpoint(ChatRequest(message=question))

                self.assertEqual(response.reply, app.EXPLICIT_CONTENT_REFUSAL)
                gemini.assert_not_called()
                openrouter.assert_not_called()

    def test_offline_study_questions_recommend_reputable_resources(self):
        cases = (
            ("Explain how HTTP requests work in IT", ("MDN Web Docs", "freeCodeCamp", "W3Schools")),
            ("Explain photosynthesis for my science studies", ("Khan Academy", "OpenStax", "Nature Education")),
            ("Where can I learn about crop rotation in agriculture?", ("FAO", "CGIAR", "AgNIC")),
            ("What are reputable resources for nutrition and health?", ("WHO", "PubMed", "Mayo Clinic")),
            ("Where can I learn accounting for business?", ("OpenStax", "Investopedia")),
        )
        for question, expected_resources in cases:
            with self.subTest(question=question):
                reply = generate_from_markdown(question)
                for resource in expected_resources:
                    self.assertIn(resource, reply)
                self.assertNotIn("I can't assist with sexual or explicit topics", reply)
                self.assertNotIn("couldn't find that detail", reply)

    def test_offline_health_study_answer_includes_professional_disclaimer(self):
        reply = generate_from_markdown("Where can I learn about diabetes and health?")

        self.assertIn("WHO", reply)
        self.assertIn("qualified healthcare professional", reply)

    def test_fallback_answers_never_contain_raw_markdown_headings(self):
        for question in (
            "How can I contact Derrick?",
            "Tell me about Derrick's projects.",
            "What technologies does Derrick work with?",
            "What is an API?",
        ):
            reply = generate_from_markdown(question)
            self.assertNotIn("#", reply, f"Raw heading in fallback for: {question}")
            self.assertNotIn("**", reply, f"Raw bold marker in fallback for: {question}")
            self.assertNotIn("[profile.md]", reply)


class ProviderConfigurationTests(unittest.TestCase):
    def test_cors_allows_vercel_and_localhost_and_preflight_headers(self):
        middleware = next(
            item for item in app.app.user_middleware
            if item.cls is app.CORSMiddleware
        )
        pattern = middleware.kwargs["allow_origin_regex"]

        for origin in (
            "https://dickens-portfolio-chi.vercel.app",
            "https://dickens-portfolio-git-main-dickens12-derrick.vercel.app",
            "https://preview-deploy.vercel.app",
            "http://localhost:5173",
            "http://localhost:3000",
            "http://127.0.0.1:4173",
        ):
            with self.subTest(allowed=origin):
                self.assertRegex(origin, pattern)

        for origin in (
            "http://insecure-app.vercel.app",
            "https://evil.com",
            "https://vercel.app.evil.com",
        ):
            with self.subTest(rejected=origin):
                self.assertNotRegex(origin, pattern)

        self.assertEqual(middleware.kwargs["allow_methods"], ["GET", "POST", "OPTIONS"])
        self.assertEqual(middleware.kwargs["allow_headers"], ["Content-Type", "Authorization"])

    def test_lightweight_health_endpoint_returns_ok(self):
        self.assertEqual(app.lightweight_health_check(), {"status": "ok"})

    def test_gemini_key_2_is_used_when_primary_key_is_missing(self):
        env = {
            "GEMINI_API_KEY": "",
            "GEMINI_API_KEY_2": "secondary-test-key",
            "OPENROUTER_API_KEY": "",
            "SUPABASE_URL": "",
            "SUPABASE_SERVICE_ROLE_KEY": "",
        }
        with patch.dict(os.environ, env, clear=False):
            reloaded = importlib.reload(app)
            self.assertEqual(reloaded.GEMINI_API_KEY, "secondary-test-key")
            self.assertEqual(reloaded.GEMINI_KEY_SOURCE, "GEMINI_API_KEY_2")
            self.assertEqual(reloaded.OPENROUTER_MODEL, "meta-llama/llama-3.3-70b-instruct:free")
            self.assertIsNotNone(reloaded.gemini_client)
        importlib.reload(app)

    def test_primary_gemini_key_wins_over_secondary(self):
        env = {
            "GEMINI_API_KEY": "primary-test-key",
            "GEMINI_API_KEY_2": "secondary-test-key",
            "OPENROUTER_API_KEY": "",
            "SUPABASE_URL": "",
            "SUPABASE_SERVICE_ROLE_KEY": "",
        }
        with patch.dict(os.environ, env, clear=False):
            reloaded = importlib.reload(app)
            self.assertEqual(reloaded.GEMINI_API_KEY, "primary-test-key")
            self.assertEqual(reloaded.GEMINI_KEY_SOURCE, "GEMINI_API_KEY")
        importlib.reload(app)

    def test_whitespace_primary_gemini_key_uses_secondary(self):
        self.assertEqual(
            app._select_gemini_key("   ", " secondary-test-key "),
            ("secondary-test-key", "GEMINI_API_KEY_2"),
        )

    def test_health_reports_provider_priority_and_openai_disabled(self):
        with patch("app.supabase", None):
            data = health_check()
        self.assertEqual(data["provider_order"], ["gemini", "openrouter"])
        self.assertFalse(data["openai_enabled"])
        self.assertFalse(data["supabase_configured"])
        self.assertEqual(data["retrieval_mode"], "local_markdown_fallback")
        self.assertEqual(data["embedding_model"], "BAAI/bge-small-en-v1.5")
        self.assertEqual(data["embedding_dims"], 384)
        self.assertEqual(data["openrouter_model"], "meta-llama/llama-3.3-70b-instruct:free")
        self.assertEqual(app.OPENROUTER_BASE_URL, "https://openrouter.ai/api/v1")

    def test_health_reports_hybrid_search_when_supabase_configured(self):
        with patch("app.supabase", object()):
            data = health_check()
        self.assertTrue(data["supabase_configured"])
        self.assertEqual(data["retrieval_mode"], "supabase_hybrid_search")

    def test_markdown_sections_are_cached(self):
        first_load = load_markdown_sections()

        self.assertIs(first_load, load_markdown_sections())

    def test_portfolio_context_falls_back_to_local_markdown_without_supabase(self):
        with (
            patch("app.supabase", None),
            patch("app.retrieve_local_context", return_value="local context") as local_context,
        ):
            self.assertEqual(retrieve_portfolio_context("portfolio question"), "local context")

        local_context.assert_called_once_with("portfolio question")

    def test_portfolio_context_uses_supabase_hybrid_search_when_configured(self):
        fake_vec = [0.01] * 384
        fake_rows = [
            {
                "source": "projects.md",
                "content": "ShambaLink Website\nPurpose: Platform for farmers and buyers.",
                "metadata": {
                    "source": "projects.md",
                    "section": "ShambaLink Website",
                    "category": "portfolio_projects",
                },
            }
        ]
        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.return_value.data = fake_rows

        with (
            patch("app.supabase", mock_supabase),
            patch("app.embed_query", return_value=fake_vec) as mock_embed,
            patch("app.retrieve_local_context") as local_context,
        ):
            context = retrieve_portfolio_context("ShambaLink", match_count=5)

        mock_embed.assert_called_once_with("ShambaLink")
        mock_supabase.rpc.assert_called_once_with(
            "hybrid_search",
            {
                "query_text": "ShambaLink",
                "query_embedding": fake_vec,
                "match_count": 5,
            },
        )
        local_context.assert_not_called()
        self.assertIn("source: projects.md", context)
        self.assertIn("section: ShambaLink Website", context)
        self.assertIn("category: portfolio_projects", context)
        self.assertIn("Platform for farmers and buyers.", context)

    def test_portfolio_context_falls_back_when_hybrid_search_fails(self):
        mock_supabase = MagicMock()
        mock_supabase.rpc.return_value.execute.side_effect = RuntimeError("rpc timeout")

        with (
            patch("app.supabase", mock_supabase),
            patch("app.embed_query", return_value=[0.01] * 384),
            patch("app.retrieve_local_context", return_value="local fallback") as local_context,
            redirect_stdout(io.StringIO()),
        ):
            result = retrieve_portfolio_context("What is VITE_?")

        self.assertEqual(result, "local fallback")
        local_context.assert_called_once_with("What is VITE_?")

    def test_format_retrieved_chunk_normalizes_alias_and_infers_category(self):
        formatted = format_retrieved_chunk(
            {
                "source": "ict_faq_and_advice_2.md",
                "content": "VITE_ variables are public.",
                "metadata": {"section": "Environment variables"},
            }
        )
        self.assertIn("[source: ict_faq_and_advice.md | section: Environment variables | category: general_ict]", formatted)
        self.assertIn("VITE_ variables are public.", formatted)

    def test_clean_chat_reply_and_dump_detection_handle_source_metadata_labels(self):
        raw = "[source: projects.md | section: ShambaLink | category: portfolio_projects]\nDetails here."
        self.assertTrue(looks_like_raw_dump(raw))
        self.assertEqual(clean_chat_reply(raw), "Details here.")

    def test_relevant_markdown_is_passed_as_system_context(self):
        context = retrieve_local_context("How can I contact Derrick?")
        instructions = build_system_instructions(context)

        self.assertIn("ddickensomoding@gmail.com", instructions)
        self.assertIn("+256 742 258 343", instructions)
        self.assertIn("linkedin.com/in/derrick-dickens-omoding-19278840b", instructions)
        self.assertIn("Never dump raw Markdown content", instructions)
        self.assertIn("ONLY call `submit_contact_inquiry` when the visitor explicitly provides", instructions)
        self.assertIn("Reply with the documented email, phone/WhatsApp and LinkedIn instead", instructions)

    def test_openrouter_request_uses_free_router_and_system_context(self):
        client = MagicMock()
        message = client.chat.completions.create.return_value.choices[0].message
        message.content = "A concise answer."
        message.tool_calls = None

        with patch("app.openrouter_client", client):
            reply, action = generate_with_openrouter(
                "Portfolio system context",
                [],
                "How can I contact Derrick?",
            )

        self.assertEqual(reply, "A concise answer.")
        self.assertIsNone(action)
        request = client.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "meta-llama/llama-3.3-70b-instruct:free")
        self.assertEqual(request["messages"][0], {
            "role": "system",
            "content": "Portfolio system context",
        })
        self.assertEqual(request["max_tokens"], 800)

    def test_openrouter_tool_retry_and_followup_allow_800_tokens(self):
        error = RuntimeError("tools not supported")
        error.status_code = 400
        client = MagicMock()
        message = client.chat.completions.create.return_value.choices[0].message
        message.content = "A complete answer with study resources."
        message.tool_calls = None
        client.chat.completions.create.side_effect = [error, SimpleNamespace(choices=[SimpleNamespace(message=message)])]

        with patch("app.openrouter_client", client):
            reply, _ = generate_with_openrouter("Instructions", [], "Explain APIs")

        self.assertEqual(reply, "A complete answer with study resources.")
        self.assertEqual(client.chat.completions.create.call_count, 2)
        for call in client.chat.completions.create.call_args_list:
            self.assertEqual(call.kwargs["max_tokens"], 800)

    def test_openrouter_done_placeholder_returns_empty_string(self):
        client = MagicMock()
        message = client.chat.completions.create.return_value.choices[0].message
        message.content = "Done!"
        message.tool_calls = None

        with patch("app.openrouter_client", client):
            reply, _ = generate_with_openrouter("Instructions", [], "Hello!")

        self.assertEqual(reply, "")

    def test_openrouter_done_placeholder_on_tool_followup_returns_empty_string(self):
        tool_call = MagicMock()
        tool_call.function.name = "unhandled_tool"
        tool_call.id = "call-1"
        tool_call.model_dump.return_value = {"id": "call-1"}
        first = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tool_call]))]
        )
        followup = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Done!"))]
        )
        client = MagicMock()
        client.chat.completions.create.side_effect = [first, followup]

        with patch("app.openrouter_client", client):
            reply, _ = generate_with_openrouter("Instructions", [], "Hello!")

        self.assertEqual(reply, "")
        self.assertEqual(client.chat.completions.create.call_args.kwargs["max_tokens"], 800)

    def test_openrouter_empty_content_returns_empty_string(self):
        client = MagicMock()
        message = client.chat.completions.create.return_value.choices[0].message
        message.content = ""
        message.tool_calls = None

        with patch("app.openrouter_client", client):
            reply, _ = generate_with_openrouter("Instructions", [], "Hello!")

        self.assertEqual(reply, "")

    def test_openrouter_empty_tool_followup_returns_empty_string(self):
        tool_call = MagicMock()
        tool_call.function.name = "unhandled_tool"
        tool_call.id = "call-1"
        tool_call.model_dump.return_value = {"id": "call-1"}
        first = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tool_call]))]
        )
        followup = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=""))]
        )
        client = MagicMock()
        client.chat.completions.create.side_effect = [first, followup]

        with patch("app.openrouter_client", client):
            reply, _ = generate_with_openrouter("Instructions", [], "Hello!")

        self.assertEqual(reply, "")
        self.assertEqual(client.chat.completions.create.call_count, 2)

    def test_gemini_request_limits_output_tokens(self):
        client = MagicMock()
        client.chats.create.return_value.send_message.return_value.text = "A concise answer."

        with patch("app.gemini_client", client):
            reply, action = generate_with_gemini("Portfolio system context", [], "Hello!")

        self.assertEqual(reply, "A concise answer.")
        self.assertIsNone(action)
        config = client.chats.create.call_args.kwargs["config"]
        self.assertEqual(config.max_output_tokens, 600)
        self.assertTrue(config.safety_settings)
        safety = config.safety_settings[0]
        self.assertEqual(
            safety.category,
            app.types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        )
        self.assertEqual(
            safety.threshold,
            app.types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
        )

    def test_gemini_done_placeholder_returns_empty_string(self):
        client = MagicMock()
        client.chats.create.return_value.send_message.return_value.text = "Done!"

        with patch("app.gemini_client", client):
            reply, _ = generate_with_gemini("Instructions", [], "Hello!")

        self.assertEqual(reply, "")

    def test_gemini_empty_text_returns_empty_string(self):
        client = MagicMock()
        client.chats.create.return_value.send_message.return_value.text = ""

        with patch("app.gemini_client", client):
            reply, _ = generate_with_gemini("Instructions", [], "Hello!")

        self.assertEqual(reply, "")


class ProviderPriorityAndLoggingTests(unittest.TestCase):
    def test_gemini_is_tried_before_openrouter_and_logs_success(self):
        gemini = MagicMock(return_value=("You can reach Derrick at ddickensomoding@gmail.com, +256 742 258 343, and on LinkedIn.", None))
        openrouter = MagicMock(return_value=("OpenRouter answered naturally.", None))
        stdout = io.StringIO()
        with (
            patch("app.gemini_client", object()),
            patch("app.openrouter_client", object()),
            patch("app.supabase", None),
            patch("app.generate_with_gemini", gemini),
            patch("app.generate_with_openrouter", openrouter),
            redirect_stdout(stdout),
        ):
            response = chat_endpoint(ChatRequest(message="How can I contact Derrick?"))

        gemini.assert_called_once()
        openrouter.assert_not_called()
        self.assertIn("ddickensomoding@gmail.com", response.reply)
        self.assertIn("Provider used: Gemini", stdout.getvalue())

    def test_gemini_error_is_logged_before_openrouter_fallback(self):
        gemini = MagicMock(side_effect=RuntimeError("Gemini failed: 500 internal error"))
        openrouter = MagicMock(return_value=("OpenRouter answered naturally.", None))
        stdout = io.StringIO()
        with (
            patch("app.gemini_client", object()),
            patch("app.openrouter_client", object()),
            patch("app.supabase", None),
            patch("app.generate_with_gemini", gemini),
            patch("app.generate_with_openrouter", openrouter),
            redirect_stdout(stdout),
        ):
            response = chat_endpoint(ChatRequest(message="Hello!"))

        gemini.assert_called_once()
        openrouter.assert_called_once()
        self.assertEqual(response.reply, "OpenRouter answered naturally.")
        logs = stdout.getvalue()
        self.assertIn("[Gemini ERROR]", logs)
        self.assertIn("500 internal error", logs)
        self.assertIn("Provider used: OpenRouter", logs)

    def test_done_placeholder_from_providers_falls_back_to_markdown(self):
        gemini = MagicMock(return_value=("Done!", None))
        openrouter = MagicMock(return_value=("  done! ", None))
        with (
            patch("app.gemini_client", object()),
            patch("app.openrouter_client", object()),
            patch("app.generate_with_gemini", gemini),
            patch("app.generate_with_openrouter", openrouter),
            redirect_stdout(io.StringIO()),
        ):
            response = chat_endpoint(ChatRequest(message="How can I contact Derrick?"))

        gemini.assert_called_once()
        openrouter.assert_called_once()
        self.assertNotEqual(response.reply, "Done!")
        self.assertIn("ddickensomoding@gmail.com", response.reply)

    def test_provider_errors_log_when_falling_back_to_local_markdown(self):
        stdout = io.StringIO()
        with (
            patch("app.gemini_client", object()),
            patch("app.openrouter_client", object()),
            patch("app.supabase", None),
            patch("app.generate_with_gemini", side_effect=RuntimeError("Gemini failed: 500 internal error")),
            patch("app.generate_with_openrouter", side_effect=RuntimeError("OpenRouter failed: 402 payment required")),
            patch("app.gemini_permission_denied", False),
            redirect_stdout(stdout),
        ):
            response = chat_endpoint(ChatRequest(message="How can I contact Derrick?"))

        self.assertIn("ddickensomoding@gmail.com", response.reply)
        self.assertNotIn("#", response.reply)
        logs = stdout.getvalue()
        self.assertIn("[OpenRouter ERROR]", logs)
        self.assertIn("[Gemini ERROR]", logs)
        self.assertIn("FALLBACK TO LOCAL MARKDOWN", logs)

    def test_gemini_permission_denied_is_logged_once_and_skipped(self):
        stdout = io.StringIO()
        gemini = MagicMock(
            side_effect=RuntimeError(
                "Gemini failed: 403 PERMISSION_DENIED - free tier is unavailable"
            )
        )
        with (
            patch("app.openrouter_client", None),
            patch("app.gemini_client", object()),
            patch("app.supabase", None),
            patch("app.gemini_permission_denied", False),
            patch("app.generate_with_gemini", gemini),
            redirect_stdout(stdout),
        ):
            first_reply = chat_endpoint(ChatRequest(message="How can I contact Derrick?"))
            second_reply = chat_endpoint(ChatRequest(message="What is Derrick's email?"))

        gemini.assert_called_once()
        self.assertIn("ddickensomoding@gmail.com", first_reply.reply)
        self.assertIn("ddickensomoding@gmail.com", second_reply.reply)
        self.assertEqual(stdout.getvalue().count("[GEMINI WARNING]"), 1)
        self.assertNotIn("[Gemini ERROR]", stdout.getvalue())

    def test_raw_markdown_dump_from_provider_is_rejected(self):
        raw_dump = "# [profile.md]\n## Overview\nDerrick is a student.\n## Skills\nReact\n## Contact\nEmail"
        openrouter = MagicMock(return_value=(raw_dump, None))
        stdout = io.StringIO()
        with (
            patch("app.gemini_client", None),
            patch("app.openrouter_client", object()),
            patch("app.supabase", None),
            patch("app.generate_with_openrouter", openrouter),
            redirect_stdout(stdout),
        ):
            response = chat_endpoint(ChatRequest(message="How can I contact Derrick?"))

        self.assertIn("ddickensomoding@gmail.com", response.reply)
        self.assertNotIn("#", response.reply)
        self.assertIn("raw Markdown dump detected", stdout.getvalue())

    def test_clean_chat_reply_strips_heading_markers_and_source_labels(self):
        reply = clean_chat_reply("## [profile.md]\n# Contact\nEmail: ddickensomoding@gmail.com")
        self.assertEqual(reply, "Contact\nEmail: ddickensomoding@gmail.com")

    def test_clean_chat_reply_strips_arbitrary_markdown_filename_tags(self):
        reply = clean_chat_reply("## [data/private-notes.md]\n# Contact\nEmail: ddickensomoding@gmail.com")
        self.assertEqual(reply, "Contact\nEmail: ddickensomoding@gmail.com")


class StudyTutorAndSafetyInstructionTests(unittest.TestCase):
    def test_system_instructions_cover_grounding_tutoring_referrals_safety_and_health(self):
        instructions = build_system_instructions("PORTFOLIO KNOWLEDGE placeholder")

        self.assertIn("TWO-MODE ANSWERING RULES", instructions)
        for category in ("portfolio_profile", "portfolio_projects", "portfolio_resume", "general_ict"):
            self.assertIn(category, instructions)
        self.assertIn("Answer STRICTLY from the retrieved context chunks", instructions)
        self.assertIn("Never guess or invent employers, dates, degrees, jobs, skills, metrics", instructions)
        self.assertIn("If the retrieved chunks do not contain the requested fact", instructions)
        for field in ("Information Technology (IT)", "Computer Science", "Natural Sciences", "Agriculture", "Health Sciences", "Business"):
            self.assertIn(field, instructions)
        self.assertIn("study or academic question", instructions)
        self.assertIn("2-3 reputable", instructions)
        for resource in ("MDN Web Docs", "freeCodeCamp", "W3Schools", "Khan Academy", "OpenStax", "Nature Education", "FAO", "CGIAR", "AgNIC", "WHO", "PubMed", "Mayo Clinic", "CDC"):
            self.assertIn(resource, instructions)
        self.assertIn("never invent fake URLs", instructions)
        self.assertIn("consult a qualified healthcare professional", instructions)
        self.assertIn("STRICT CONTENT SAFETY", instructions)
        self.assertIn("sexual, sexually explicit, NSFW, erotic, or adult-oriented", instructions)
        self.assertIn(app.EXPLICIT_CONTENT_REFUSAL, instructions)
        self.assertIn("what can you help with?", instructions)
        self.assertNotIn("Do not answer unrelated general-knowledge topics", instructions)

    def test_system_instructions_encourage_independent_reasoning_and_innovation(self):
        instructions = build_system_instructions("PORTFOLIO KNOWLEDGE placeholder")

        self.assertIn("CRITICAL THINKING AND INNOVATION", instructions)
        self.assertIn("distinguish facts, assumptions, and proposals", instructions)
        self.assertIn("up to three meaningfully different options", instructions)
        self.assertIn("limited connectivity", instructions)
        self.assertIn("never claim to have tested, implemented, or verified anything you have not", instructions)

    def test_educational_questions_across_fields_get_explanations_and_referrals(self):
        cases = (
            (
                "Explain how REST APIs work for my IT studies",
                "REST APIs use standard HTTP methods to exchange resources between client and server. "
                "For deeper reading, see MDN Web Docs, freeCodeCamp, and W3Schools.",
            ),
            (
                "Explain photosynthesis for my science class",
                "Photosynthesis converts light energy into chemical energy in plants. "
                "For deeper reading, see Khan Academy, OpenStax, and Nature Education.",
            ),
            (
                "What is crop rotation in agriculture?",
                "Crop rotation grows different crops in sequence to protect soil fertility. "
                "For deeper reading, see FAO, CGIAR, and AgNIC.",
            ),
            (
                "What is hypertension? Where can I learn more?",
                "Hypertension is persistently high blood pressure. For deeper reading, see WHO, "
                "PubMed, and Mayo Clinic. Consult a qualified healthcare professional for personal "
                "medical advice or diagnosis.",
            ),
            (
                "Explain supply and demand in business",
                "Supply and demand describe how prices respond to availability and buyer interest. "
                "For deeper reading, see OpenStax and Investopedia.",
            ),
        )
        for question, answer in cases:
            with self.subTest(question=question):
                self.assertFalse(app._is_explicit_content_query(question))
                gemini = MagicMock(return_value=(answer, None))
                with (
                    patch("app.gemini_client", object()),
                    patch("app.openrouter_client", None),
                    patch("app.generate_with_gemini", gemini),
                    redirect_stdout(io.StringIO()),
                ):
                    response = chat_endpoint(ChatRequest(message=question))

                gemini.assert_called_once()
                instructions = gemini.call_args.args[0]
                self.assertIn("TWO-MODE ANSWERING RULES", instructions)
                self.assertEqual(response.reply, answer)
                self.assertNotEqual(response.reply, "Done!")

    def test_openrouter_study_fallback_returns_explanation_and_referrals(self):
        answer = (
            "Photosynthesis converts sunlight into energy stored in glucose. "
            "For deeper reading, see Khan Academy, OpenStax, and Nature Education."
        )
        openrouter = MagicMock(return_value=(answer, None))
        with (
            patch("app.gemini_client", None),
            patch("app.openrouter_client", object()),
            patch("app.generate_with_openrouter", openrouter),
            redirect_stdout(io.StringIO()),
        ):
            response = chat_endpoint(ChatRequest(message="Explain photosynthesis and recommend resources"))

        openrouter.assert_called_once()
        self.assertEqual(response.reply, answer)


class HeadingChunkingAndIngestionTests(unittest.TestCase):
    def test_splits_on_level_2_headings_with_expected_metadata(self):
        sample = (
            "# ICT Projects\n\n"
            "Intro summary.\n\n"
            "## Personal Portfolio\n"
            "- Purpose: One-page site.\n\n"
            "## ShambaLink Website\n"
            "- Purpose: Connects farmers and buyers.\n"
        )
        chunks = ingest.chunk_markdown_by_heading(sample, "projects.md")

        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[0]["metadata"]["section"], "Introduction")
        self.assertEqual(chunks[1]["metadata"], {
            "source": "projects.md",
            "section": "Personal Portfolio",
            "category": "portfolio_projects",
            "chunk_index": 1,
        })
        self.assertEqual(chunks[2]["metadata"]["section"], "ShambaLink Website")
        self.assertIn("Connects farmers and buyers.", chunks[2]["content"])

    def test_normalizes_ict_faq_alias_and_maps_all_categories(self):
        sample = "# Title\n\n## What is VITE_?\nVITE_ vars are public.\n"
        chunks = ingest.chunk_markdown_by_heading(sample, "ict_faq_and_advice_2.md")

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["source"], "ict_faq_and_advice.md")
        self.assertEqual(chunks[0]["metadata"]["source"], "ict_faq_and_advice.md")
        self.assertEqual(chunks[0]["metadata"]["section"], "What is VITE_?")
        self.assertEqual(chunks[0]["metadata"]["category"], "general_ict")

        self.assertEqual(ingest.get_source_category("profile.md"), "portfolio_profile")
        self.assertEqual(ingest.get_source_category("projects.md"), "portfolio_projects")
        self.assertEqual(ingest.get_source_category("resume.md"), "portfolio_resume")
        self.assertEqual(ingest.get_source_category("ict_faq_and_advice.md"), "general_ict")

    def test_ingest_clears_existing_rows_and_inserts_384_dim_records(self):
        mock_supabase = MagicMock()
        fake_embed_model = MagicMock()
        fake_embed_model.embed.side_effect = lambda texts: [[0.5] * 384 for _ in texts]

        with redirect_stdout(io.StringIO()):
            records = ingest.ingest(
                clear_existing=True,
                supabase_client=mock_supabase,
                embed_model=fake_embed_model,
            )

        self.assertGreater(len(records), 0)
        mock_supabase.table.assert_any_call("portfolio_documents")
        mock_supabase.table.return_value.delete.return_value.neq.assert_called_once_with("id", 0)
        mock_supabase.table.return_value.insert.assert_called_once()
        inserted = mock_supabase.table.return_value.insert.call_args.args[0]
        self.assertEqual(len(inserted), len(records))
        for row in inserted:
            self.assertEqual(len(row["embedding"]), 384)
            self.assertIn("source", row["metadata"])
            self.assertIn("section", row["metadata"])
            self.assertIn("category", row["metadata"])
            self.assertNotIn("ict_faq_and_advice_2.md", row["source"])

    def test_embed_texts_rejects_wrong_dimension(self):
        fake_embed_model = MagicMock()
        fake_embed_model.embed.return_value = [[0.1] * 128]
        with self.assertRaises(ValueError):
            ingest.embed_texts(["test"], embed_model=fake_embed_model)


if __name__ == "__main__":
    unittest.main()
