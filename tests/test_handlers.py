"""Offline unit tests for the OpenAI handler call shapes.

These tests use mock clients (no network, no API key) to lock in the exact
methods and arguments the app uses against the OpenAI SDK. If a future SDK
change or refactor alters a call, these tests fail fast.

Run with:  python -m pytest tests/ -q     (or)     python -m unittest discover tests
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

# Make the project root importable when tests are run from anywhere.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import json
import tempfile

import analytics
from api_handler import (
    send_query_get_response,
    generate_quiz,
    quiz_to_markdown,
    grade_quiz,
    extract_answers_from_image,
    INSTRUCTIONS,
    QUIZ_INSTRUCTIONS,
    GRADER_INSTRUCTIONS,
    DEFAULT_MODEL,
)
from file_upload import (
    get_or_create_vector_store,
    list_vector_store_files,
    upload_files_to_vector_store,
    delete_all_files,
    VECTOR_STORE_NAME,
)


from chat_gen import generate_html


def make_uploaded_file(name, data=b"%PDF-1.4 fake"):
    """Mimic a Streamlit UploadedFile: has .name and .getvalue()."""
    f = MagicMock()
    f.name = name
    f.getvalue.return_value = data
    return f


class TestSendQuery(unittest.TestCase):
    def test_uses_responses_api_with_file_search(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="42")

        answer = send_query_get_response(client, "What is 6x7?", "vs_123")

        self.assertEqual(answer, "42")
        client.responses.create.assert_called_once()
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["model"], DEFAULT_MODEL)
        self.assertEqual(kwargs["instructions"], INSTRUCTIONS)
        self.assertEqual(kwargs["input"], "What is 6x7?")
        self.assertEqual(
            kwargs["tools"],
            [{"type": "file_search", "vector_store_ids": ["vs_123"]}],
        )

    def test_custom_model_is_forwarded(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="ok")

        send_query_get_response(client, "q", "vs_1", model="gpt-4o")

        self.assertEqual(client.responses.create.call_args.kwargs["model"], "gpt-4o")

    def test_empty_output_falls_back_to_message(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="")

        answer = send_query_get_response(client, "q", "vs_1")

        self.assertEqual(answer, "Server issue, try again")


MCQ_JSON = json.dumps({"questions": [
    {"number": 1, "type": "mcq", "question": "PV rises when the rate?",
     "options": ["A. Up", "B. Down", "C. Flat", "D. Doubles"],
     "answer": "B", "source": "Lec 2.pdf, p3", "explanation": "lower rate raises PV"},
    {"number": 2, "type": "mcq", "question": "FV of $1 at 10%?",
     "options": ["A. 1.1", "B. 0.9", "C. 1.0", "D. 2.0"],
     "answer": "A", "source": "Lec 2.pdf, p4", "explanation": "1*1.1"},
]})


class TestGenerateQuiz(unittest.TestCase):
    def _client(self, text=MCQ_JSON):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text=text)
        return client

    def test_mcq_returns_structured_questions(self):
        client = self._client()

        out = generate_quiz(client, "vs_1", num_questions=7, quiz_type="Multiple choice")

        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["type"], "mcq")
        self.assertEqual(out[0]["answer"], "B")
        self.assertEqual(len(out[0]["options"]), 4)
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["model"], DEFAULT_MODEL)
        self.assertEqual(kwargs["instructions"], QUIZ_INSTRUCTIONS)
        self.assertEqual(kwargs["tools"],
                         [{"type": "file_search", "vector_store_ids": ["vs_1"]}])
        self.assertEqual(kwargs["text"], {"format": {"type": "json_object"}})
        self.assertIn("7", kwargs["input"])
        self.assertIn("multiple-choice", kwargs["input"])

    def test_short_answer_spec_differs(self):
        client = self._client(text=json.dumps({"questions": []}))

        generate_quiz(client, "vs_1", num_questions=4, quiz_type="Short answer")

        spec = client.responses.create.call_args.kwargs["input"]
        self.assertIn("4", spec)
        self.assertIn("short-answer", spec)
        self.assertNotIn("multiple-choice", spec)

    def test_custom_model_forwarded(self):
        client = self._client()

        generate_quiz(client, "vs_1", model="gpt-4.1")

        self.assertEqual(client.responses.create.call_args.kwargs["model"], "gpt-4.1")

    def test_invalid_json_returns_empty_list(self):
        out = generate_quiz(self._client(text="not json"), "vs_1")

        self.assertEqual(out, [])


class TestQuizToMarkdown(unittest.TestCase):
    QUIZ = [
        {"number": 1, "type": "mcq", "question": "PV rises when the rate?",
         "options": ["A. Up", "B. Down"], "answer": "B",
         "source": "Lec 2.pdf", "explanation": "lower rate raises PV"},
    ]

    def test_reveal_answers_includes_answer_key(self):
        md = quiz_to_markdown(self.QUIZ, reveal_answers=True)
        self.assertIn("1. PV rises when the rate?", md)
        self.assertIn("- A. Up", md)
        self.assertIn("## Answer Key", md)
        self.assertIn("**B**", md)
        self.assertIn("Lec 2.pdf", md)

    def test_hide_answers_omits_key(self):
        md = quiz_to_markdown(self.QUIZ, reveal_answers=False)
        self.assertNotIn("Answer Key", md)
        self.assertIn("PV rises", md)


class TestGradeQuiz(unittest.TestCase):
    QUIZ = MCQ_JSON  # not used directly; we pass parsed data below
    QUIZ_DATA = [
        {"number": 1, "answer": "B", "question": "q1", "options": ["A. x", "B. y"]},
        {"number": 2, "answer": "A", "question": "q2", "options": ["A. p", "B. q"]},
    ]
    GRADING_JSON = json.dumps({
        "results": [
            {"number": 1, "correct": True, "score": 1, "student_answer": "B",
             "correct_answer": "B", "feedback": ""},
            {"number": 2, "correct": False, "score": 0, "student_answer": "B",
             "correct_answer": "A", "feedback": "A is right per Lec 2.pdf"},
        ],
        "summary": "1 of 2 correct",
    })

    def _client(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text=self.GRADING_JSON)
        return client

    def test_grades_and_computes_score(self):
        client = self._client()

        out = grade_quiz(client, "vs_1", self.QUIZ_DATA, {1: "B", 2: "B"})

        self.assertEqual(out["correct"], 1)
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["percent"], 50)
        self.assertEqual(out["summary"], "1 of 2 correct")
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["instructions"], GRADER_INSTRUCTIONS)
        self.assertEqual(kwargs["tools"],
                         [{"type": "file_search", "vector_store_ids": ["vs_1"]}])
        self.assertEqual(kwargs["text"], {"format": {"type": "json_object"}})
        # The student's answers must be embedded in the grading request.
        self.assertIn('"student_answer": "B"', kwargs["input"])

    def test_invalid_json_grading_falls_back(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="oops")

        out = grade_quiz(client, "vs_1", self.QUIZ_DATA, {1: "B"})

        self.assertEqual(out["results"], [])
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["percent"], 0)


class TestExtractAnswersFromImage(unittest.TestCase):
    def test_vision_call_shape_and_parse(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(
            output_text=json.dumps({"answers": {"1": "B", "2": "A"}}))
        quiz_data = [{"number": 1}, {"number": 2}]

        out = extract_answers_from_image(client, b"\x89PNG fake", "image/png", quiz_data)

        self.assertEqual(out, {1: "B", 2: "A"})
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["text"], {"format": {"type": "json_object"}})
        content = kwargs["input"][0]["content"]
        types = [c["type"] for c in content]
        self.assertIn("input_image", types)
        self.assertIn("input_text", types)
        img = next(c for c in content if c["type"] == "input_image")
        self.assertTrue(img["image_url"].startswith("data:image/png;base64,"))

    def test_unreadable_image_returns_empty(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="??")

        out = extract_answers_from_image(client, b"x", "image/jpeg", [{"number": 1}])

        self.assertEqual(out, {})


class TestAnalytics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = self.tmp.name
        analytics.init_db(self.db)

    def tearDown(self):
        os.unlink(self.db)

    def _rows(self, table):
        with analytics._connect(self.db) as conn:
            return conn.execute(f"SELECT * FROM {table}").fetchall()

    def test_init_is_idempotent(self):
        analytics.init_db(self.db)  # second call must not error
        self.assertEqual(self._rows("qa_events"), [])

    def test_log_qa(self):
        analytics.log_qa("What is RAG?", "Retrieval...", 1.5, path=self.db)
        rows = self._rows("qa_events")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["question"], "What is RAG?")
        self.assertAlmostEqual(rows[0]["latency_seconds"], 1.5)

    def test_log_quiz_attempt_writes_attempt_and_per_question_rows(self):
        quiz_data = [
            {"number": 1, "question": "q1", "source": "Lec 1.pdf"},
            {"number": 2, "question": "q2", "source": "Lec 2.pdf"},
        ]
        grading = {
            "correct": 1, "total": 2, "percent": 50,
            "results": [
                {"number": 1, "correct": True},
                {"number": 2, "correct": False},
            ],
        }
        attempt_id = analytics.log_quiz_attempt("Multiple choice", grading, quiz_data, 42.0, path=self.db)

        attempts = self._rows("quiz_attempts")
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0]["percent"], 50)
        self.assertAlmostEqual(attempts[0]["duration_seconds"], 42.0)

        results = self._rows("quiz_results")
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["attempt_id"] == attempt_id for r in results))
        topics = {r["topic"]: r["is_correct"] for r in results}
        self.assertEqual(topics["Lec 1.pdf"], 1)
        self.assertEqual(topics["Lec 2.pdf"], 0)

    def test_clear_all_empties_every_table(self):
        analytics.log_qa("q", "a", 1.0, path=self.db)
        analytics.log_quiz_attempt(
            "Multiple choice",
            {"correct": 1, "total": 1, "percent": 100,
             "results": [{"number": 1, "correct": True}]},
            [{"number": 1, "question": "q1", "source": "Lec 1.pdf"}],
            10.0, path=self.db,
        )

        analytics.clear_all(path=self.db)

        self.assertEqual(self._rows("qa_events"), [])
        self.assertEqual(self._rows("quiz_attempts"), [])
        self.assertEqual(self._rows("quiz_results"), [])

    def test_missing_source_defaults_to_unspecified(self):
        quiz_data = [{"number": 1, "question": "q1", "source": ""}]
        grading = {"correct": 0, "total": 1, "percent": 0,
                   "results": [{"number": 1, "correct": False}]}
        analytics.log_quiz_attempt("Short answer", grading, quiz_data, 5.0, path=self.db)

        self.assertEqual(self._rows("quiz_results")[0]["topic"], "Unspecified")


class TestHtmlExport(unittest.TestCase):
    MESSAGES = [
        {"role": "user", "content": "What is present value?"},
        {"role": "assistant", "content": "It is **today's worth** of future cash."},
    ]

    def test_quiz_section_included_when_provided(self):
        html = generate_html(self.MESSAGES, quiz="## Answer Key\n1. B — see Lec 2.pdf")

        self.assertIn("Generated Quiz", html)
        self.assertIn("Answer Key", html)
        self.assertIn("Lec 2.pdf", html)
        self.assertIn("Session Report", html)

    def test_no_quiz_section_without_quiz(self):
        html = generate_html(self.MESSAGES)

        self.assertNotIn("Generated Quiz", html)
        # Chat content still renders.
        self.assertIn("present value", html.lower())

    def test_export_works_with_quiz_and_no_messages(self):
        html = generate_html([], quiz="1. Define RAG.")

        self.assertIn("Generated Quiz", html)
        self.assertIn("Define RAG", html)


class TestVectorStore(unittest.TestCase):
    def test_get_or_create_returns_existing_by_name(self):
        client = MagicMock()
        client.vector_stores.list.return_value = [
            SimpleNamespace(id="vs_other", name="something-else"),
            SimpleNamespace(id="vs_match", name=VECTOR_STORE_NAME),
        ]

        vs_id = get_or_create_vector_store(client)

        self.assertEqual(vs_id, "vs_match")
        client.vector_stores.create.assert_not_called()

    def test_get_or_create_creates_when_missing(self):
        client = MagicMock()
        client.vector_stores.list.return_value = []
        client.vector_stores.create.return_value = SimpleNamespace(id="vs_new")

        vs_id = get_or_create_vector_store(client)

        self.assertEqual(vs_id, "vs_new")
        client.vector_stores.create.assert_called_once_with(name=VECTOR_STORE_NAME)

    def test_list_files_returns_ids(self):
        client = MagicMock()
        client.vector_stores.files.list.return_value = SimpleNamespace(
            data=[SimpleNamespace(id="file_a"), SimpleNamespace(id="file_b")]
        )

        ids = list_vector_store_files(client, "vs_1")

        self.assertEqual(ids, ["file_a", "file_b"])
        client.vector_stores.files.list.assert_called_once_with(vector_store_id="vs_1")

    def test_upload_uses_upload_and_poll_with_name_and_bytes(self):
        client = MagicMock()
        client.vector_stores.files.upload_and_poll.side_effect = [
            SimpleNamespace(id="vsf_1"),
            SimpleNamespace(id="vsf_2"),
        ]
        files = [make_uploaded_file("a.pdf", b"A"), make_uploaded_file("b.pdf", b"B")]

        attached = upload_files_to_vector_store(client, "vs_1", files)

        self.assertEqual(attached, ["vsf_1", "vsf_2"])
        self.assertEqual(client.vector_stores.files.upload_and_poll.call_count, 2)
        first_kwargs = client.vector_stores.files.upload_and_poll.call_args_list[0].kwargs
        self.assertEqual(first_kwargs["vector_store_id"], "vs_1")
        self.assertEqual(first_kwargs["file"], ("a.pdf", b"A"))

    def test_upload_skips_none_entries(self):
        client = MagicMock()
        client.vector_stores.files.upload_and_poll.return_value = SimpleNamespace(id="vsf_1")

        attached = upload_files_to_vector_store(client, "vs_1", [None, make_uploaded_file("a.pdf")])

        self.assertEqual(attached, ["vsf_1"])
        self.assertEqual(client.vector_stores.files.upload_and_poll.call_count, 1)

    def test_delete_all_removes_from_store_and_storage(self):
        client = MagicMock()
        client.vector_stores.files.list.return_value = SimpleNamespace(
            data=[SimpleNamespace(id="file_a"), SimpleNamespace(id="file_b")]
        )

        deleted = delete_all_files(client, "vs_1")

        self.assertEqual(deleted, ["file_a", "file_b"])
        self.assertEqual(client.vector_stores.files.delete.call_count, 2)
        client.vector_stores.files.delete.assert_any_call(vector_store_id="vs_1", file_id="file_a")
        client.files.delete.assert_any_call("file_a")
        client.files.delete.assert_any_call("file_b")

    def test_delete_all_tolerates_storage_delete_failure(self):
        client = MagicMock()
        client.vector_stores.files.list.return_value = SimpleNamespace(
            data=[SimpleNamespace(id="file_a")]
        )
        client.files.delete.side_effect = Exception("already gone")

        # Should not raise even though the underlying file delete fails.
        deleted = delete_all_files(client, "vs_1")

        self.assertEqual(deleted, ["file_a"])


if __name__ == "__main__":
    unittest.main()
