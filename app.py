# Built-in modules
import time

# Third-party modules
import streamlit as st
from openai import OpenAI

# Local modules
import analytics
from api_handler import (
    send_query_get_response,
    generate_quiz,
    quiz_to_markdown,
    grade_quiz,
    extract_answers_from_image,
    DEFAULT_MODEL,
)
from chat_gen import generate_html
from file_upload import (
    get_or_create_vector_store,
    check_and_upload_files,
    delete_all_files,
)

st.set_page_config(page_title='academyEX Copilot', page_icon='favicon.png', layout='wide')

# Ensure the analytics SQLite store exists before anything logs to it.
analytics.init_db()

# Combined academyEX Copilot logo. Embedded as a base64 SVG data-URI so it stays
# crisp at any size and survives Streamlit's HTML sanitizer (which strips inline
# <svg> but allows <img>).
import base64

with open('academyex-copilot-logo.svg', encoding='utf-8') as _f:
    _LOGO_DATA_URI = 'data:image/svg+xml;base64,' + base64.b64encode(_f.read().encode('utf-8')).decode('ascii')


def render_logo(target, width_px):
    target.markdown(
        f'<img src="{_LOGO_DATA_URI}" alt="academyEX Copilot" '
        f'style="max-width:{width_px}px;width:100%;display:block;margin:0.25rem 0 0.5rem;">',
        unsafe_allow_html=True,
    )


def render_grading(grading):
    """Render the LLM grading results: score, then per-question feedback."""
    st.markdown('### Results')
    st.metric('Score', f"{grading['correct']} / {grading['total']}  ({grading['percent']}%)")
    st.progress(grading['percent'] / 100)
    if grading.get('summary'):
        st.caption(grading['summary'])
    for r in grading.get('results', []):
        is_correct = r.get('correct')
        icon = '✅' if is_correct else '❌'
        # Auto-expand wrong answers so the explanation is visible.
        with st.expander(f"{icon} Question {r.get('number')}", expanded=not is_correct):
            st.markdown(f"**Your answer:** {r.get('student_answer') or '—'}")
            st.markdown(f"**Correct answer:** {r.get('correct_answer', '')}")
            if r.get('feedback'):
                st.markdown(f"**Explanation:** {r['feedback']}")

# academyEX brand accents. Primary orange lives in the Streamlit theme
# (.streamlit/config.toml); gold and violet are layered in here as secondary
# accents the theme has no dedicated slot for.
BRAND_ORANGE = '#ff6100'
BRAND_GOLD = '#e2b104'
BRAND_VIOLET = '#6341b1'
st.markdown(
    f"""
    <style>
    /* Tri-colour brand bar under the header */
    .ax-brandbar {{
        height: 6px;
        border-radius: 3px;
        margin: 0.25rem 0 1.25rem 0;
        background: linear-gradient(90deg, {BRAND_ORANGE} 0%, {BRAND_GOLD} 50%, {BRAND_VIOLET} 100%);
    }}
    /* Section headings get a gold underline */
    h2 {{
        border-bottom: 2px solid {BRAND_GOLD};
        padding-bottom: 0.25rem;
    }}
    /* Sidebar heading in violet */
    section[data-testid="stSidebar"] h2 {{
        color: {BRAND_VIOLET};
        border-bottom-color: {BRAND_VIOLET};
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

render_logo(st, 360)
st.markdown(
    '<p style="font-size:1.15rem;color:#444;margin:0 0 0.25rem;">Your AI learning companion — grounded in your own course materials</p>',
    unsafe_allow_html=True,
)
st.markdown('<div class="ax-brandbar"></div>', unsafe_allow_html=True)


# RAG Function Description
st.markdown("## About academyEX Copilot")
rag_description = """
academyEX Copilot is an AI learning companion built for mid-career professionals. Using Retrieval-Augmented Generation (RAG), it grounds every answer in your own course materials — so responses are accurate, contextual, and cite their sources rather than guessing. Upload your programme content, ask questions in plain language, and get clear, exploratory explanations that build real capability for the realities of modern work.
"""
st.markdown(rag_description)

# OpenAI API Key Input
api_key = st.text_input(label='Enter your OpenAI API Key', type='password')

if api_key:
    # If API key is entered, initialize the OpenAI client and proceed with app functionality
    client = OpenAI(api_key=api_key)

    # Find (or create) the vector store that backs Retrieval-Augmented Generation.
    # Cached in session state so we don't re-query it on every Streamlit rerun.
    if "vector_store_id" not in st.session_state:
        try:
            st.session_state.vector_store_id = get_or_create_vector_store(client)
        except Exception as e:
            st.error(f"Could not connect to OpenAI with this API key: {e}")
            st.stop()
    vector_store_id = st.session_state.vector_store_id

    # File Handling Section
    files_info = check_and_upload_files(client, vector_store_id)

    st.markdown(f'Number of files uploaded in the assistant: :violet[{len(files_info)}]')
    st.divider()

    # Sidebar for Additional Features
    render_logo(st.sidebar, 200)
    st.sidebar.caption('Powered by academyEX')
    st.sidebar.page_link('pages/1_Analytics_Dashboard.py', label='📊 Analytics Dashboard')

    # Model selection for the tutor's responses.
    model = st.sidebar.selectbox(
        'Model',
        options=['gpt-4o-mini', 'gpt-4o', 'gpt-4.1-mini', 'gpt-4.1'],
        index=0,
    )

    # Quiz generator — reuses the RAG pipeline to build questions from the materials.
    st.sidebar.divider()
    st.sidebar.subheader('📝 Quiz Generator')
    quiz_type = st.sidebar.radio('Question type', ['Multiple choice', 'Short answer'])
    num_questions = st.sidebar.slider('Number of questions', 3, 10, 5)
    if st.sidebar.button('Generate Quiz'):
        if files_info:
            with st.spinner('Generating a quiz from your course materials...'):
                quiz_data = generate_quiz(
                    client, vector_store_id, num_questions, quiz_type, model
                )
            st.session_state.quiz_data = quiz_data
            # Markdown (with answer key) for display and the HTML export.
            st.session_state.quiz = quiz_to_markdown(quiz_data, reveal_answers=True)
            # New quiz invalidates any previous grading; start the time-on-task clock.
            st.session_state.pop('grading', None)
            st.session_state.quiz_started_at = time.time()
            st.session_state.quiz_type_taken = quiz_type
            if not quiz_data:
                st.sidebar.warning('Could not generate a quiz. Please try again.')
        else:
            st.sidebar.warning('Upload course materials before generating a quiz.')

    st.sidebar.divider()
    # Adding a button in the sidebar to delete all files from the vector store
    if st.sidebar.button('Delete All Files from Assistant'):
        deleted = delete_all_files(client, vector_store_id)
        for file_id in deleted:
            st.sidebar.success(f'Deleted file: {file_id}')
        if not deleted:
            st.sidebar.info('No files to delete.')

    if st.sidebar.button('Generate Session Report'):
        html_data = generate_html(
            st.session_state.get('messages', []),
            quiz=st.session_state.get('quiz'),
        )
        st.sidebar.download_button(label="Download Session Report as HTML",
                                        data=html_data,
                                        file_name="academyex_copilot_session.html",
                                        mime="text/html")


    # Generated Quiz (if any) — take it in the app and have it auto-graded.
    quiz_data = st.session_state.get('quiz_data')
    if quiz_data:
        st.subheader('📝 Quiz')

        def _record_attempt(grading):
            """Log a graded attempt with its time-on-task to the analytics DB."""
            started = st.session_state.pop('quiz_started_at', None)
            duration = (time.time() - started) if started else 0.0
            analytics.log_quiz_attempt(
                st.session_state.get('quiz_type_taken', 'Quiz'),
                grading, quiz_data, duration,
            )

        answer_method = st.radio(
            'How would you like to answer?',
            ['Type my answers', 'Upload a photo of my answers'],
            horizontal=True,
        )

        if answer_method == 'Type my answers':
            with st.form('quiz_form'):
                student_answers = {}
                for q in quiz_data:
                    label = f"{q['number']}. {q['question']}"
                    if q['type'] == 'mcq' and q['options']:
                        choice = st.radio(label, q['options'], index=None, key=f"q{q['number']}")
                        # Store just the option letter (e.g. "B") for grading.
                        student_answers[q['number']] = choice.split('.')[0].strip() if choice else ''
                    else:
                        student_answers[q['number']] = st.text_area(label, key=f"q{q['number']}")
                submitted = st.form_submit_button('Submit for grading')
            if submitted:
                with st.spinner('Grading your answers against the course materials...'):
                    st.session_state.grading = grade_quiz(
                        client, vector_store_id, quiz_data, student_answers, model
                    )
                _record_attempt(st.session_state.grading)
        else:
            st.caption('Take a clear photo of your handwritten answer sheet (number each answer).')
            photo = st.file_uploader('Answer sheet photo', type=['png', 'jpg', 'jpeg'])
            if st.button('Read & grade my photo'):
                if photo:
                    with st.spinner('Reading your answer sheet...'):
                        detected = extract_answers_from_image(
                            client, photo.getvalue(), photo.type, quiz_data, model
                        )
                    if detected:
                        st.info('Detected answers — ' + ', '.join(
                            f"{n}: {a}" for n, a in sorted(detected.items())))
                        with st.spinner('Grading against the course materials...'):
                            st.session_state.grading = grade_quiz(
                                client, vector_store_id, quiz_data, detected, model
                            )
                        _record_attempt(st.session_state.grading)
                    else:
                        st.warning('Could not read any answers from that image. Try a clearer photo.')
                else:
                    st.warning('Please upload a photo first.')

        if st.session_state.get('grading'):
            render_grading(st.session_state.grading)

        with st.expander('Show answer key'):
            st.markdown(st.session_state.quiz)
        st.download_button(
            label='Download Quiz as Markdown',
            data=st.session_state.quiz,
            file_name='academyex_copilot_quiz.md',
            mime='text/markdown',
        )
        st.divider()

    # Main Chat Interface
    st.subheader('Your conversation with academyEX Copilot 📜')
    st.caption('You can download the chat history as HTML using the option in the sidebar on the left.')
    if "messages" not in st.session_state:
        st.session_state.messages = []

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"], unsafe_allow_html=True)

    if prompt := st.chat_input("Ask academyEX Copilot a question about your course materials"):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant", avatar='👨🏻‍🏫'):
            message_placeholder = st.empty()
            start = time.time()
            with st.spinner('Thinking...'):
                response = send_query_get_response(client, prompt, vector_store_id, model)
            latency = time.time() - start
            message_placeholder.markdown(response)
            st.session_state.messages.append({"role": "assistant", "content": response})
            # Log the interaction for the analytics dashboard.
            analytics.log_qa(prompt, response, latency)

else:
    # Prompt for API key if not entered
    st.warning("Please enter your OpenAI API Key to use academyEX Copilot.")
