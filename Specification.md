# TripPilot AI — Project Specification

## 1. Project Overview

TripPilot AI is an AI-powered travel planning application that generates
personalized travel itineraries through a conversational interface.

Users can specify their travel preferences, receive recommendations,
and interact with the AI agent to refine their itinerary.

## 2. Goals

### Goals

- Understand modern AI Engineering and agent architectures.
- Learn LangGraph, tool calling, MCP, and multi-agent systems.
- Practice Evaluation-Driven Development (EDD).
- Evaluate architectural trade-offs between single-agent and
  multi-agent systems.

## 3. Technology Stack

- Frontend: React, TypeScript, Vite, Tailwind CSS
- Backend: Python, FastAPI, Pydantic
- LLM: OpenAI API
- Agent Orchestration: LangGraph
- Agent Architecture: Single-Agent, ReAct Pattern
-　Tools: SerpApi MCP Server (Google Flights, Google Hotels, Google Search)

## 4. Requirements

### Functional Requirements

- Users can interact with the AI agent through a chat interface.
- Users can specify destinations, dates, budget, and preferences.
- The agent can search for flights, accommodation, and attractions.
- The agent can generate personalized day-by-day itineraries.
- The agent can estimate travel expenses.
- Users can refine their itinerary through conversation.
- The agent maintains conversation context and itinerary state.

## 5. Agent Architecture

### Single Agent + MCP

A single travel planning agent follows the ReAct (Reasoning and Acting) pattern, using LangGraph to manage the agent loop, state, conditional routing, and human interaction.

### Agent Loop

```mermaid
flowchart TD
    request([Travel request]) --> state[Update agent state]
    state --> decide{LLM selects the next action}
    decide -->|Search| search[Query SerpApi through MCP]
    decide -->|Ask User| pause[Save state and pause for clarification]
    decide -->|Finish| plan([Return the final travel plan])
    search -->|Search results| state
    pause -->|User replies| resume[Resume the LangGraph loop]
    resume -->|User response| state
```

1. The LLM evaluates the current state and determines the next action.
2. The backend executes the selected tool or requests user input.
3. The result is added to the agent state.
4. The LLM evaluates the updated state.
5. The loop continues until sufficient information is collected, and the agent generates the final travel plan.

### Available Actions

- **Search:** Retrieve external information through MCP tools.
- **Ask User:** Request additional information or clarification through human-in-the-loop.
- **Finish:** Generate the final travel plan and terminate the loop.

### Core Components

- **System Prompt:** Defines the agent's objectives, decision-making rules, and termination criteria.
- **Structured Output and Tool Calling:** Enable programmatic interpretation of LLM decisions.
- **Agent State:** Stores conversation history, user preferences, and tool results.
- **Conditional Routing:** Determines the next execution path based on LLM output.
- **Human-in-the-Loop:** Supports execution interruption and resumption.
- **Checkpointing:** Persists and restores agent state.
- **Guardrails:** Enforce tool permissions, input/output validation, and execution limits.

### Learning Objectives

- ReAct agent architecture
- Prompt engineering
- Tool calling and structured output
- Agent orchestration with LangGraph
- Context and state management
- MCP integration
- Human-in-the-loop and checkpointing
- Guardrails
- Agent evaluation and observability

## 6. Tool Specifications

All external search tools are accessed through the existing SerpApi MCP Server using LangChain MCP Adapters. No custom MCP server implementation is required.

### Google Flights — SerpApi

- Search available flights.
- Retrieve flight prices, airlines, schedules, and stopovers.
- Compare flight options.

### Google Hotels — SerpApi

- Search accommodation.
- Retrieve accommodation prices, ratings, and availability information.
- Compare accommodation options.

### Google Search — SerpApi

- Search attractions, restaurants, and local information.
- Retrieve public transport and destination information.
- Collect additional context for itinerary generation.

### Ask User — Local Tool

- Request missing information or clarification.
- Pause agent execution using LangGraph interrupts.
- Resume execution after receiving the user's response.

### Budget Calculator — Local Tool

- Calculate estimated travel expenses.
- Validate total costs against the user's budget.

### Tool Integration

- The LLM determines which tool to use and generates its arguments.
- The Python backend executes the selected tool through the MCP client or a local function.
- Tool results are added to the agent state for subsequent LLM evaluation.

External search functionality is subject to SerpApi availability, authentication, and usage limits. Mock data may be used during development and testing.

## 7. Evaluation-Driven Development (EDD)

### Development Approach

Define requirements, evaluation criteria, and evaluation datasets
before implementing the agent.

Evaluate each architecture against the same dataset to measure
improvements, regressions, and architectural trade-offs.

### Evaluation Methods

- LLM-as-a-Judge: Evaluate subjective output quality.
- Deterministic Evaluation: Validate objective requirements.
- Human Evaluation: Validate the reliability of automated evaluators.
- Execution Metrics: Measure performance and operational costs.

## 8. Development Roadmap

### Phase 1: Requirements and Evaluation Design

- Define functional requirements and success criteria.
- Create evaluation datasets and test scenarios.
- Establish evaluation metrics and methods.

### Phase 2: Single Agent + MCP Implementation

- Define the system prompt, agent state, and output schemas.
- Implement the ReAct agent loop using LangGraph.
- Integrate SerpApi tools through MCP.
- Implement human-in-the-loop and checkpointing.
- Implement guardrails and error handling.
- Develop the FastAPI backend and React chat interface.
- Implement state persistence and response streaming.

### Phase 3: Evaluation and Improvement

- Integrate LangSmith for evaluation and observability.
- Evaluate itinerary quality, tool selection, and budget compliance.
- Analyse execution latency, token usage, and API costs.
- Identify failure cases and refine prompts, tools, and guardrails.
- Conduct end-to-end testing.

