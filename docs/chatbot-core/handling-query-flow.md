# Agent Query Flow Diagram

This diagram describes the experimental `get_chatbot_reply_new_architecture` flow in
[chat_service.py](../../chatbot-core/api/services/chat_service.py). The [API routes](../../chatbot-core/api/routes/chatbot.py)
use `get_chatbot_reply` for HTTP requests and `get_chatbot_reply_stream` for WebSocket responses.

```mermaid
flowchart TD
    A[Query] --> B{Agent classifies the query as}

    B -->|Multi-Question Query| C2[Split the request into individual queries]
    C2 --> D2[Simple query procedure]
    D2 --> |Repeat for each remaining query| D2
    D2 --> E2[Assemble Final Response]

    B -->|Simple Query| H{Retriever Agent selects which retrieval tool to use and with what parameters}
    H --> |Plugin Case| J1[Plugin Search Tool]
    H --> |Docs Case| I2[Docs search tool]
    H --> |Threads Case| J3[Thread search tool]

    J1 --> G{Supported graph query?}
    G -->|Yes| G1[Graph query parser and traversal]
    G1 --> G2[Append graph relationships and evidence]
    G2 --> J4[Combine context results]
    G -->|No| J4
    J4 --> J2{Check relevance}

    I2 --> J4

    J3 --> J4

    J2 --> |Relevant context| Final[Final response]
    J2 --> |Medium/Low relevant context| I3[Reformulate query]
    I3 --> H
    J2 --> |Very Low relevant context| Z1[Explain that the available context is insufficient]

    Z1 --> Final
    E2 --> Final
```
