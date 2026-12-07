| "which local models do you have?" | Each Ollama model on this PC with its size in GB, and which one is the backup brain. No call to Claude. See [LOCAL_BRAIN.md](LOCAL_BRAIN.md#manage-models-by-voice) |
| "download qwen 2.5 7b" | Downloads a local model in the background and says when it's done or why it failed. Only qwen 2.5 3b, qwen 2.5 7b and llama 3.2 3b; it says the size and checks the free disk space first. One download at a time |
| "update the local brain" | Fetches the newest copy of the backup brain's Ollama model in the background and says whether anything changed |
| "remove qwen 2.5 7b" | Asks "Remove qwen 2.5 7b? Say yes to confirm." and deletes the model only after a yes. The backup brain's model is never removed |
