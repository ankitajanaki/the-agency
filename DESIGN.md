## User story
As a small business owner or early-stage startup founder, I want to be able to develop marketing materials, evaluate performance of various marketing campaigns, curate and tailor future events, and understand feedback from users and customers without hiring an in-house or external marketing team to gain visibility, grow, and boost engagement.

## Design
The Agency is broken down into several components. There are three key specialist agents, namely, the insights analyst, the customer researcher, and the content studio strategist.  Beyond these specialists, there is a key orchestrator agent that plans and routes requests to the appropriate agents in the appropriate order such that a cohesive output response can be produced.

### Insights Analyst
To elaborate further on the various specialists, the insights analyst agent employs Text2SQL over a generated mock marketing database. 

<details>
<summary>Data</summary>
The data for the Insights Analyst comes from a SQLite marketing database. It is created using the generate_marketing_data.py file in the repo under /scripts. All of the data is fictional, and we leverage faker and embed “trends” and “patterns” into the data.
</details>

### Customer Researcher
The customer researcher leverages RAG, and it leverages hybrid search and reranking. The documents for this agent are also fake data that includes information from “customers” like surveys, interviews, and reviews.

<details>
<summary>Data</summary>
The data for the Customer Researcher comes from documents. These documents are interview transcripts, surveys, and reviews. To reiterate, this is mock data. The interview transcripts were generated using an LLM, and the survey data connects with the marketing database via event_ids.
</details>

### Content Studio
Lastly, the content studio strategist is the in-house “content creator.” This agent drafts posts for various social media platforms for the given business. More technically, it is built adopting the generator/critic paradigm. Each generator gets a brief which covers information like the goals, platforms, and research themes, and it creates a draft. The critic scores the draft based on a given brand rubric, and the generator can edit the draft up to 3 times.

<details>
<summary>
Data
</summary>
The data for the content studio comes from brand documents. This includes a brand voice guide, platform rules, and compliance rules.
</details>

### Orchestrator
The orchestration is featured in the router planner agent, which reads a request and prior context before creating a structured plan that details the specialist agents required for the request and their dependencies.

### Hand-Offs and Interactions
There is a small hand-off agent that takes previous answers from an agent for the following steps for the other agents. For example, there are placeholder values throughout the next step questions that look like {highest_attended_event}, which get filled later with the actual database values like {Grand Opening}. The dependencies and order of agent calls is known by the orchestrator agent.

## Evaluation


## Token cost


## Metrics


## Risks