from rootsmagic_mcp.ollama import OllamaClient


def test_ollama_model_must_be_explicit():
    client = OllamaClient("http://localhost:11434")
    try:
        client.generate("", "test")
    except ValueError:
        pass
    else:
        raise AssertionError("empty model was accepted")
