# ICT Questions and Practical Advice

This document provides general ICT explanations and practical guidance relevant to web development, mobile applications, databases, cloud services, and the portfolio assistant. These are general answers, not claims about Derrick's personal work or qualifications.

## What does ICT mean?
ICT stands for Information and Communication Technology. It covers the computers, software, networks, data, and communication services used to create, store, process, secure, and exchange information.

## What is the difference between frontend and backend?
The **frontend** is the part of an application users see and interact with, such as a React website. The **backend** handles server-side logic, data access, authentication, and integrations. A browser frontend should call a backend API for privileged operations instead of exposing database passwords or private service keys.

## What is an API?
An API is a defined way for software components to communicate. A web application commonly sends an HTTP request to an API endpoint and receives a response, often in JSON. Useful API practices include validating input, returning meaningful HTTP status codes, documenting request and response shapes, and protecting private operations with authentication and authorization.

## What is the difference between a database and an API?
A database stores and retrieves data. An API provides a controlled interface through which an application can request operations. A backend API can validate requests and enforce access rules before reading or writing a database.

## What are PostgreSQL and vector search?
PostgreSQL is a relational database that stores structured information in tables and supports SQL queries. With the `pgvector` extension enabled, PostgreSQL can also store vector embeddings and compare them by similarity. An embedding is a numeric representation of text produced by an embedding model; similar meanings can have nearby vectors.

For a retrieval-augmented assistant, a typical flow is:
1. Split source documents into manageable text chunks.
2. Generate an embedding for each chunk using one chosen embedding model.
3. Store the chunk, its metadata, and its vector in PostgreSQL.
4. Embed a user question with the same model.
5. Retrieve the most similar permitted chunks and provide them as context to the language model.

The database vector column's dimensions must match the embedding model output. Use the same model for indexing and querying, and keep source names or paths as metadata so answers can be traced back to documents.

## What is CORS?
Cross-Origin Resource Sharing (CORS) is a browser security mechanism that controls whether a web page served from one origin can call a server on another origin. If Vite runs on one origin and FastAPI on another, configure the API to allow the exact frontend origin(s) needed. CORS is not authentication and does not prevent non-browser clients from calling an API.

## How should frontend and backend environment variables be handled?
Variables prefixed with `VITE_` are included in frontend code and must be treated as public. They may hold public configuration such as an API base URL, but never database passwords, service-role keys, or private AI-provider keys. Keep secrets in the backend environment or deployment secret manager, and access them only in server-side code.

## What is the difference between a public/anonymous key and a service-role key?
A public/anonymous key is intended for use in a client only when database access is protected by correctly configured Row Level Security (RLS) policies. A service-role key is privileged and bypasses RLS; keep it on a trusted server and never ship it to a browser or expose it in frontend environment variables. Choose the narrowest permissions that meet the application's needs.

## What is Row Level Security?
Row Level Security (RLS) is a PostgreSQL feature for controlling which rows a database role can read or change. For client-accessible tables, enable RLS and create policies that reflect the application's authentication and data-ownership rules. Test policies with different user roles; hiding a table or using CORS does not replace database authorization.

## How can I troubleshoot an application that cannot reach its API?
Check these items in order:
1. Confirm the backend process is running and note its actual host and port.
2. Request the API health endpoint directly, such as `/api/health`.
3. Check that the frontend API base URL is correct and has no unintended trailing path.
4. Inspect the browser Network and Console panels for the request URL, HTTP status, and CORS errors.
5. Read the backend logs for the matching request and exception.
6. Confirm the backend's environment variables are set without printing secrets into logs.

For a deployed site, `127.0.0.1` refers to the visitor's own device, not your hosted backend. Configure the deployed frontend with the backend's public HTTPS URL and allow the deployed frontend origin in the API's CORS settings.

## How should an API protect data?
- Validate request bodies and impose reasonable size limits.
- Require authentication and authorize each operation on the server.
- Keep secrets out of source control, frontend bundles, URLs, and logs.
- Use HTTPS for deployed services.
- Apply database RLS where appropriate and grant only necessary permissions.
- Rate-limit public endpoints and return errors without leaking stack traces or credentials.
- Back up important data and verify that restore procedures work.

## What are embeddings and why do they help an assistant?
Embeddings represent text as numeric vectors so a system can find passages that are semantically related to a question, even when they use different wording. They support retrieval; they do not themselves generate an answer or guarantee correctness. The assistant should answer from retrieved, relevant source text and state when the available information is insufficient.

## What is a good way to learn a new ICT technology?
Start with the problem the technology solves, then build a small working example. Read the official documentation, use version control, test both expected and invalid inputs, and write down setup and deployment steps. Avoid adding tools before understanding how they fit the application.

## General ICT terms
- **CRUD:** Create, Read, Update, and Delete—the common operations for managing records.
- **REST API:** A style of HTTP API that uses resource-oriented routes and standard HTTP methods.
- **CI/CD:** Automated processes for checking, building, and delivering software changes.
- **Responsive design:** Layout and interaction choices that adapt to different screen sizes and input methods.
- **Authentication vs. authorization:** Authentication establishes who a user is; authorization determines what that user may do.
