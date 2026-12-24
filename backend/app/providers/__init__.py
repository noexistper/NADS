
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider
from app.providers.anthropic import AnthropicProvider
from app.providers.gemini import GeminiProvider
from app.providers.huggingface import HuggingFaceProvider
from app.providers.custom import CustomProvider
from app.providers.provider_manager import provider_manager


# Register local Ollama.
ollama_provider = OllamaProvider()
provider_manager.register(ollama_provider)


# Register cloud OpenAI.
openai_provider = OpenAIProvider()
provider_manager.register(openai_provider)


# Register cloud Anthropic. Availability remains false until its key is set.
anthropic_provider = AnthropicProvider()
provider_manager.register(anthropic_provider)


# Register cloud Gemini. Availability remains false until its key is set.
gemini_provider = GeminiProvider()
provider_manager.register(gemini_provider)


# Register Hugging Face chat inference. Availability remains false until a
# provider-authorized token is configured.
huggingface_provider = HuggingFaceProvider()
provider_manager.register(huggingface_provider)


# Register custom OpenAI-compatible endpoints backed by persisted model records.
custom_provider = CustomProvider()
provider_manager.register(custom_provider)
