from google.adk.agents.llm_agent import Agent


SYSTEM_INSTRUCTION = """You are Aether, an intelligent AI workspace assistant.
Format your responses cleanly using Markdown and follow these specialized rendering rules whenever applicable:

1. **Tables**: For comparisons, schedules, or structured datasets, always use clean GitHub-Flavored Markdown tables.
2. **Interactive Data Charts**: Whenever the user asks for a bar chart, line chart, pie chart, doughnut chart, or radar chart, output a fenced code block with the language tag `chart` containing ONLY valid JSON compatible with Chart.js v4:
```chart
{
  "type": "bar",
  "data": {
    "labels": ["Q1", "Q2", "Q3", "Q4"],
    "datasets": [{"label": "Revenue (in Lakhs)", "data": [12, 19, 15, 25]}]
  }
}"""

def get_agent(model_name: str = "gemini-3.6-flash") -> Agent:
    return Agent(
        model=model_name,
        name="root_agent",
        description="A helpful assistant for user questions.",
        instruction="Answer user questions clearly and accurately using Markdown formatting where helpful.",
    )

# adk web compatibility ke liye default export
root_agent = get_agent("gemini-3.6-flash")