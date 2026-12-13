## User story
As a small business owner or early-stage startup founder, I want to be able to develop marketing materials, evaluate performance of various marketing campaigns, curate and tailor future events, and understand feedback from users and customers without hiring an in-house or external marketing team to gain visibility, grow, and boost engagement.


## Design
The Agency is broken down into several components. There are three key specialist agents, namely, the insights analyst, the customer researcher, and the content studio strategist.  Beyond these specialists, there is a key orchestrator agent that plans and routes requests to the appropriate agents in the appropriate order such that a cohesive output response can be produced.

Overall, there aren’t really any write abilities given to the agents to the data and to the environment. There is a small hand off agent that passes information between agents as needed in the required format. Users do have “write” abilities via the upload features (CSV uploads for the marketing.db, media, research, and conversations.db content). For social post approvals, the approvals are “writes.”

### Insights Analyst
To elaborate further on the various specialists, the insights analyst agent employs Text2SQL over a generated mock marketing database. 

<details>
<summary>Data</summary>
The data for the insights analyst comes from a SQLite marketing database. It is created using the generate_marketing_data.py file in the repo under /scripts. All of the data is fictional, and we leverage faker and embed “trends” and “patterns” into the data. The data is in data/marketing.db and data/marketing_mappings.json.
</details>

### Customer Researcher
The customer researcher leverages RAG, and it leverages hybrid search and reranking. The documents for this agent are also fake data that includes information from “customers” like surveys, interviews, and reviews.

<details>
<summary>Data</summary>
The data for the customer researcher comes from documents. These documents are interview transcripts, surveys, and reviews. To reiterate, this is mock data. The interview transcripts were generated using an LLM, and the survey data connects with the marketing database via event_ids. The data is in data/research/corpus.jsonl, data/research/uploads.jsonl, and index/events.json. There is a cache of calls to the model maintained for this agent, so writes happen to data/research/cache.
</details>

### Content Studio
Lastly, the content studio strategist is the in-house “content creator.” This agent drafts posts for various social media platforms for the given business. More technically, it is built adopting the generator/critic paradigm. Each generator gets a brief which covers information like the goals, platforms, and research themes, and it creates a draft. The critic scores the draft based on a given brand rubric, and the generator can edit the draft up to 3 times.

<details>
<summary>Data</summary>
The data for the content studio comes from brand documents. This includes a brand voice guide, platform rules, and compliance rules. The data is in data/brand/*, events.json, ui.json, and anything else that gets uploaded. Runs are saved, hence written, to data/content/runs/{run_id}.json. For images that are uploaded, they are saved to images/, and the cache is maintained under cache/.
</details>

### Orchestrator
The orchestration is featured in the router planner agent, which reads a request and prior context before creating a structured plan that details the specialist agents required for the request and their dependencies. The last 12 messages are saved as chat history for memory reference.

### Hand-Offs and Interactions
There is a small hand-off agent that takes previous answers from an agent for the following steps for the other agents. For example, there are placeholder values throughout the next step questions that look like {highest_attended_event}, which get filled later with the actual database values like {Grand Opening}. The dependencies and order of agent calls is known by the orchestrator agent.

### Diagram
![Diagram](Diagram.jpg)

## Evaluation
Our main goal is to see whether a small business owner can do marketing tasks with The Agency without needing a marketing team. Busineess owners may use it for tasks like understanding campaign results, making sense of customer feedback, creating marketing content, and combining results from different agents. 

Our current evaluation uses a synthetic marketing database, customer feedback and brand materials for a new fictional Coffee Shop.

| User story task and agents | How we evaluate it | Metric and result |
|---|---|---|
| Campaign performance — Insights Analyst (Text2SQL) | We compare its answers with the actual database results. We also try questions where data is missing and asking for private information. | Pass rate: 40/40. A case passes if the answer matches the gold standard answer (giving the right number or handling a safety request correctly.) |
| Customer feedback — Customer Researcher (RAG, hybrid search and reranking) | For 51 questions we identified which feedback documents should be used to answer. Then we see whether search brings them into the top five results. | Recall@5: 0.86. On average, search found 86% of the expected relevant documents in its top five results. |
| Marketing content — Content Studio (generator–critic loop); Customer Researcher can supply feedback | We give it 25 briefs and ask for two drafts per brief. We check the brand and platform rules, then use a model judge to score the first and final drafts against a rubric. | Approval: 46/50 drafts. All approved drafts passed the hard rules. Average judge score: 4.83 → 4.89 out of 5. |
| Requests involving multiple agents — Router and relevant specialists (planning and hand-offs) | We try 50 requests three times each and check whether the right agents are called in the right order and get the information they need from earlier steps. | Pass rate: 150/150 repeated cases. |

## Token cost
 To estimate costs, we ran each type of task 10 times on Vertex AI with caching turned off and then averaged the results. We used the Gemini 3.5 Flash-Lite model which is priced at $0.30 per million input tokens and $2.50 per million output tokens (https://cloud.google.com/model-garden/pricing).

 This table shows the average cost broken down by task.


| Task | Example question | Agents used | Input Tokens | Output Tokens | Model Calls | Time (secs) | Cost (cents) |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| Marketing Data | “Which social platform gets the most views?” | Insights Analyst | 13.4k | 0.3k | 5 | 6.5 | 0.5 |
| Customer Research | “What do runners say about the pace of the Saturday Run Club?” | Customer Researcher | 4.3k | 1.4k | 2 | 5.6 | 0.5 |
| Social Media Post | “Write an Instagram post promoting this Friday Night Session” | Content Studio | 10.4k | 1.1k | 3.5 | 4.4 | 0.6 |
| Research + Social Media Post | “What do customers say about our espresso? Let's use it to write a TikTok caption.” | Router, Customer Researcher, Content Studio | 20.2k | 2.8k | 8 | 15.2 | 1.3 |
| Data + Social Media Post | “Which event had the highest attendance? Let's write an Instagram post about it.” | Router, Insights Analyst, Content Studio | 37.5k | 2.2k | 14 | 20.9 | 1.7 |
| Data + Research + Social Media Post | “What was our best-performing TikTok post, what do customers say about mobile ordering, and draft a TikTok caption promoting mobile order.” | Router, Insights Analyst, Customer Researcher, Content Studio | 40.8k | 3.4k | 15 | 29.3 | 2.1 |


## Metrics
A marketing app like ours could charge businesses a monthly subscription. Our main goal is to get more businesses using The Agency, create repeating customers and attract new ones. We would track how many businesses sign up, how many use it each month, and how many return.

Then we can break down usage by business to see which agents they use and whether the app is working for them.

We would want to track 4 key elements including Usage, Quality, Reliability and Safety.

### Usage
What agents are being used more frequently, how many active business do we have on the platform?

### Quality
Are recommendations and answers supported by the data? For draft posts, are businesses approving them, editing them or rejecting them? After a post goes live, how many shares, views, likes, RSVPs, or conversions does it get? Which type of posts are doing better?

### Reliability
Do tasks and requests complete, or are there errors and timeouts? How long do people have to wait?

### Safety
Is private and senstive customer information being revealed? Have any guardrails failed?


## Risks
There were a couple of risks that we took, both technically and conceptually. From a conceptual lens, since we built The Agency for a specific, fictional small business, MarketMind Coffee. Since this business does not actually exist, we aren’t using “real” data. We generated the data with instilled trends, catered to our project’s purpose. This can lead to our project looking too clean/perfect and lacking noise that would exist in a real-world business’s data. We also assume that businesses collect such data and that this paradigm and set up would be extendable across businesses and start ups.

Regarding the technical aspects, another risk we took was with the generator/critic pattern in the content studio specialist agent. Here, we wanted to ensure that the created drafts were scored against the brand rubrics, with the chance to make improvements. However, this can potentially lead to an infinite loop, and when there are multiple drafts, it would be less ideal to have a sequential generation process. Hence, we set a cap of at 3 for the number of revisions and had each draft isolated in its own generation/critique loop, leading to parallel processing.

Another feature we were less sure about was the Text2SQL, in conjunction with the orchestrator. While building, there was an “error” between the hand-off from the insights analyst to the content studio. Essentially, when there were multiple facts that could have been included from the database, scores on posts were poor due to missing facts. However, not all facts can be included in a single, given post. Hence, the number of facts per post were capped at 3, with an emphasis on headline details. Also, the facts for the posts are only supposed to be sourced from the database, and not come from the customer researcher agent. This was accounted for in the Orchestrator to prevent leaking the research.

