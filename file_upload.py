import streamlit as st

# Name of the vector store that holds this app's course materials. We look it up
# by name so the same store is reused across sessions for a given API key.
VECTOR_STORE_NAME = "EduMentor-AITutor"


def get_or_create_vector_store(client, name=VECTOR_STORE_NAME):
    """Return the id of the app's vector store, creating it if it doesn't exist."""
    for vector_store in client.vector_stores.list():
        if vector_store.name == name:
            return vector_store.id
    return client.vector_stores.create(name=name).id


def list_vector_store_files(client, vector_store_id):
    """Return the file ids currently attached to the vector store."""
    return [f.id for f in client.vector_stores.files.list(vector_store_id=vector_store_id).data]


def upload_files_to_vector_store(client, vector_store_id, uploaded_files):
    """Upload Streamlit-uploaded files and attach them to the vector store.

    ``upload_and_poll`` uploads each file, attaches it to the store, and blocks
    until OpenAI has finished indexing it, so the material is searchable right away.
    """
    attached_file_ids = []
    for uploaded_file in uploaded_files:
        if uploaded_file is not None:
            vector_store_file = client.vector_stores.files.upload_and_poll(
                vector_store_id=vector_store_id,
                file=(uploaded_file.name, uploaded_file.getvalue()),
            )
            attached_file_ids.append(vector_store_file.id)
    return attached_file_ids


def delete_all_files(client, vector_store_id):
    """Detach and delete every file in the vector store. Returns deleted file ids."""
    deleted = []
    for f in client.vector_stores.files.list(vector_store_id=vector_store_id).data:
        client.vector_stores.files.delete(vector_store_id=vector_store_id, file_id=f.id)
        # Also remove the underlying file object so it doesn't linger in storage.
        try:
            client.files.delete(f.id)
        except Exception:
            pass
        deleted.append(f.id)
    return deleted


def check_and_upload_files(client, vector_store_id):
    """Show the upload widget and attach any selected PDFs to the vector store.

    Returns the list of file ids attached to the store after any upload.
    """
    files_info = list_vector_store_files(client, vector_store_id)
    if not files_info:
        st.warning("No Files Included, Upload Educational Material")

    uploaded_files = st.file_uploader("Choose PDF files", type="pdf", accept_multiple_files=True)

    if st.button("Upload and Attach Files"):
        if uploaded_files:
            try:
                attached = upload_files_to_vector_store(client, vector_store_id, uploaded_files)
                if attached:
                    st.success(f"{len(attached)} files successfully attached.")
                files_info = list_vector_store_files(client, vector_store_id)
            except Exception as e:
                st.error(f"An error occurred while attaching files: {e}")
        else:
            st.warning("Please select at least one file to upload.")

    return files_info
