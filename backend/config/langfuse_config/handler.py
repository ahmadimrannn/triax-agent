from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from dotenv import load_dotenv
from utils.redaction import install_logging_redaction, redact

load_dotenv()
install_logging_redaction()

# Initialize Langfuse client
langfuse = Langfuse(mask=lambda *, data, **kwargs: redact(data))

# Initialize Langfuse CallbackHandler for Langchain (tracing)
langfuse_handler = CallbackHandler()
