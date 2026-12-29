from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from dotenv import load_dotenv
from utils.redaction import redact

load_dotenv()

# Initialize Langfuse client
langfuse = Langfuse(mask=lambda *, data, **kwargs: redact(data))

# Initialize Langfuse CallbackHandler for Langchain (tracing)
langfuse_handler = CallbackHandler()
