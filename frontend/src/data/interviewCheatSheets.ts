export interface RoundCheatSheet {
  roundTitle: string;
  focus: string;
  expectedQuestions: string[];
  prepGuide: string[];
}

export const ROLE_ROUND_CHEAT_SHEETS: Record<string, RoundCheatSheet[]> = {
  "Backend / Software Engineering": [
    {
      roundTitle: "OA / Coding Screen",
      focus: "DSA (arrays, trees, graphs, DP) and SQL/API fundamentals",
      expectedQuestions: [
        "Two Sum / 3Sum / Subarray Sum Equals K (HashMap + Prefix Sum, O(n)).",
        "Longest substring without repeating characters (Sliding Window).",
        "Minimum window substring covering all characters of target string.",
        "Merge overlapping intervals & minimum meeting rooms required (Sorting + Min-Heap).",
        "Trapping Rain Water / Container With Most Water (Two Pointers).",
        "Top K frequent elements & Kth largest element in an array (Heap / QuickSelect).",
        "Binary Search on answer: Koko Eating Bananas / Split Array Largest Sum / Search in Rotated Sorted Array.",
        "Linked List: Reverse in K-groups, Detect & remove cycle (Floyd's Tortoise & Hare), Merge K sorted lists.",
        "Trees: Lowest Common Ancestor, Level-order traversal, Validate BST, Serialize/Deserialize Binary Tree.",
        "Graphs: Number of Islands (BFS/DFS), Course Schedule I & II (Topological Sort), Shortest path in grid / Dijkstra.",
        "Dynamic Programming: Climbing Stairs, Coin Change, House Robber, Longest Increasing Subsequence, Edit Distance / Knapsack.",
        "Stacks & Queues: Valid Parentheses, Next Greater Element (Monotonic Stack), Largest Rectangle in Histogram.",
        "Strings & Greedy: Group Anagrams, Longest Palindromic Substring, Jump Game, Gas Station.",
        "SQL: Find the 2nd / Nth highest salary per department using DENSE_RANK() / ROW_NUMBER().",
        "SQL: Identify employees earning more than their manager (Self Join).",
        "SQL: Compute 7-day rolling revenue / retention cohort and deduplicate latest row per user_id.",
        "REST/API MCQs: Idempotency (PUT vs POST vs PATCH), HTTP status codes (400/401/403/404/409/429/503), pagination.",
      ],
      prepGuide: [
        "State brute-force first, then optimize time & space complexity before writing code.",
        "Test edge cases: empty input, duplicates, single element, negative numbers, overflow, large constraints.",
        "Time-box yourself: ~15 min for Easy, ~25 min for Medium, ~35 min for Hard.",
        "Practice window functions (ROW_NUMBER, RANK, DENSE_RANK, LAG/LEAD), CTEs, and GROUP BY HAVING.",
      ],
    },
    {
      roundTitle: "Technical Round 1",
      focus: "Core language depth, OOP, concurrency, and problem solving",
      expectedQuestions: [
        "Explain HashMap internals, hashCode()/equals() contract, collision handling, and resizing (Java/Python dict).",
        "Process vs thread, concurrency vs parallelism, race conditions, deadlocks, and livelocks.",
        "How do synchronized, ReentrantLock, volatile, AtomicInteger, and ThreadPoolExecutor work?",
        "How does Garbage Collection / memory management work (Young/Old gen, Stop-The-World, memory leaks)?",
        "Immutable classes, String pool, pass-by-value vs pass-by-reference, checked vs unchecked exceptions.",
        "SOLID principles with a real refactoring example from production code.",
        "Design Patterns you used: Strategy, Factory, Builder, Singleton (thread-safe), Observer, Decorator.",
        "Live coding: Implement an LRU Cache (HashMap + Doubly Linked List, O(1) get/put).",
        "Live coding: Implement a thread-safe bounded Blocking Queue / Producer-Consumer.",
        "Live coding: Implement a simple in-memory TTL cache or Rate Limiter.",
        "Database fundamentals: B-Tree vs Hash indexes, composite index column order, ACID & isolation levels.",
        "Spring Boot / FastAPI internals: Dependency Injection, IoC lifecycle, middleware/filters, connection pooling.",
        "Async messaging: Kafka partitions, consumer groups, offsets, at-least-once vs exactly-once delivery.",
        "HTTP/HTTPS, TCP 3-way handshake, DNS resolution, REST vs gRPC vs GraphQL trade-offs.",
      ],
      prepGuide: [
        "Explain WHY a data structure or pattern fits — not just its textbook definition.",
        "Talk through edge cases, null checks, and thread safety during live coding.",
        "Be ready to trace real bugs you hit (N+1 queries, memory leaks, connection pool exhaustion).",
      ],
    },
    {
      roundTitle: "System Design / LLD",
      focus: "REST API design, database schema, caching, and scalability",
      expectedQuestions: [
        "Design a URL Shortener (TinyURL) with custom aliases, analytics, and expiration.",
        "Design a distributed Rate Limiter (Token Bucket, Sliding Window Counter, Redis Lua).",
        "Design a scalable Notification / Messaging Service (Email, SMS, Push with SendGrid/Twilio + Kafka).",
        "Design a News Feed / Social Timeline (fan-out on write vs fan-out on read, celebrity users).",
        "Design a Job Scheduler / Delayed Task Queue with retries and dead-letter queues (DLQ).",
        "Design a File Storage / Upload Service (S3 presigned URLs, chunking, CDN, metadata DB).",
        "Design an E-Commerce Flash Sale / Seat Booking System (preventing double-booking / overselling).",
        "Design a Distributed Search / Autocomplete Service (Trie / Elasticsearch / prefix caching).",
        "LLD: Design a Parking Lot (multiple floors, vehicle types, pricing strategy).",
        "LLD: Design Splitwise (expense splitting, debt simplification, balances).",
        "LLD: Design BookMyShow / Movie Ticket Booking (seat locks, concurrency, payment timeout).",
        "LLD: Design an Elevator System or Chess / Snake & Ladder.",
        "DB Scaling: Sharding strategies, read replicas, consistent hashing, SQL vs NoSQL choice.",
        "Caching: Cache-Aside vs Write-Through vs Write-Behind, stampede, hot keys, TTL eviction.",
      ],
      prepGuide: [
        "Follow 4 steps: Requirements & Scale -> API & DB Schema -> High-Level Diagram -> Bottlenecks & Trade-offs.",
        "Estimate rough QPS, storage, and read/write ratio upfront.",
        "Explicitly cover observability (metrics/logs/alerts), retries with backoff, and failure modes.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Past architecture decisions, production ownership, and behavioral fit",
      expectedQuestions: [
        "Walk through the most complex backend system or feature you owned end-to-end.",
        "Tell me about a Sev1/production outage you resolved — timeline, root cause, and prevention.",
        "Describe a technical disagreement with a senior engineer or PM and how you resolved it.",
        "Tell me about a time you had to deliver under a tight deadline with ambiguous requirements.",
        "Give an example where you simplified an over-engineered design or eliminated tech debt.",
        "Describe a mistake or bug you shipped to production — what changed afterward?",
        "How do you handle code reviews, mentoring juniors, and raising engineering bar?",
        "What metric (latency, uptime, cost, defect rate) are you proudest of improving?",
        "Tell me about a time you said 'no' or pushed back on scope.",
        "Why this team/role, and what problems do you want to own in the next 12 months?",
      ],
      prepGuide: [
        "Use STAR (Situation, Task, Action, Result) and keep each answer under 2 minutes.",
        "Lead with 'I' (your specific decision/action), backed by real numbers.",
        "Prepare 2 thoughtful questions about team architecture, on-call health, and 6-month goals.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Walk me through your background in 60 seconds.",
        "Why are you looking to switch from your current company right now?",
        "What is your current notice period and earliest possible joining date (buyout possible)?",
        "Are you comfortable with the work location, hybrid days, and shift/on-call timings?",
        "What is your current CTC breakdown (fixed, variable, ESOPs/RSUs) and expected CTC?",
        "Do you have any active offers or late-stage interviews right now?",
        "What kind of team culture and manager style helps you do your best work?",
        "What are your career goals for the next 2–3 years?",
        "Do you have any questions about the role, team, benefits, or interview process?",
      ],
      prepGuide: [
        "Keep reasons for leaving positive — growth, scale, ownership, and learning.",
        "Know your exact fixed base, variable, and joining timeline before the call.",
        "Ask about review cycles, growth ladder, onboarding plan, and final decision timeline.",
      ],
    },
  ],

  "Frontend / UI Engineering": [
    {
      roundTitle: "Machine Coding / JS",
      focus: "JavaScript/TypeScript fundamentals, closures, async/await, and DOM",
      expectedQuestions: [
        "Implement debounce() and throttle() from scratch (leading/trailing options).",
        "Polyfill Promise.all(), Promise.allSettled(), Promise.race(), and Promise.any().",
        "Deep clone an object handling nested arrays, Dates, Maps, Sets, and circular references.",
        "Implement Array.prototype.map, filter, reduce, and flat(depth).",
        "Explain the Event Loop: call stack, microtasks (Promises), macrotasks (setTimeout, rAF).",
        "Closures, hoisting, TDZ, `this` binding, call/apply/bind, and prototypal inheritance.",
        "Build a searchable Autocomplete / Typeahead input with AbortController cancellation.",
        "Build a Star Rating, Accordion, Tabs, or Multi-select Dropdown with keyboard support.",
        "Build a Todo / Kanban Board with drag-and-drop and localStorage persistence.",
        "Build a Toast Notification manager or nested Comment Thread component.",
        "Event delegation, bubbling vs capturing, CSS specificity, Flexbox vs Grid.",
        "Flatten a deeply nested JSON object into dot-notation keys.",
      ],
      prepGuide: [
        "Always handle loading, empty, error, and disabled states cleanly.",
        "Support keyboard navigation (Tab, Enter, Escape, Arrow keys) and ARIA basics.",
      ],
    },
    {
      roundTitle: "Framework Deep-Dive",
      focus: "React/Angular state management, rendering performance, and accessibility",
      expectedQuestions: [
        "Why do unnecessary re-renders occur and when do React.memo/useMemo/useCallback actually help?",
        "Explain React reconciliation, Fiber architecture, and why array index keys break state.",
        "Stale closures inside useEffect/setInterval and how to fix them cleanly.",
        "Design custom hooks: useDebounce, usePrevious, useIntersectionObserver, useFetch.",
        "Controlled vs uncontrolled inputs, form validation, and error boundaries.",
        "Server state vs client state (React Query/SWR vs Zustand/Redux/Context).",
        "How does SSR / CSR / SSG / ISR / React Server Components differ?",
        "Preventing race conditions in search/filter requests with AbortController.",
        "TypeScript generics, discriminated unions, utility types (Partial, Pick, Omit, Record).",
        "Unit & integration testing with Vitest/Jest + React Testing Library.",
      ],
      prepGuide: [
        "Explain real performance or state-sync bugs you fixed in production.",
      ],
    },
    {
      roundTitle: "Frontend System Design",
      focus: "Component architecture, caching, bundle optimization, and web vitals",
      expectedQuestions: [
        "Design a social news feed / infinite scroll list handling 10k+ items (virtualization).",
        "Design a real-time chat or collaborative document UI (WebSockets, optimistic updates).",
        "Design a reusable Data Table / Modal / Form component API for a design system.",
        "How would you diagnose and improve LCP, CLS, and INP on a slow web app?",
        "Design client-side caching, pagination, and offline retry behavior.",
        "Bundle optimization: code splitting, tree shaking, lazy routes, dynamic imports.",
        "Frontend security: XSS, CSP headers, CSRF, clickjacking, and safe auth cookie storage.",
        "Internationalization (i18n), RTL support, and responsive image delivery (srcset/WebP).",
      ],
      prepGuide: [
        "Cover component tree, data/state shape, API contracts, accessibility, and performance.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Product collaboration, design handoff, and cross-team ownership",
      expectedQuestions: [
        "Walk through a complex UI feature you shipped and its user/business impact.",
        "Tell me about a UX trade-off you negotiated with Product or Design.",
        "Describe a production performance win and the exact metrics before vs after.",
        "How do you mentor peers and maintain UI quality across pull requests?",
        "Tell me about a tricky cross-browser or mobile responsiveness bug you solved.",
      ],
      prepGuide: [
        "Frame technical decisions around user experience, speed, and maintainability.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Introduce yourself in 60 seconds and share why this role interests you.",
        "Notice period, joining flexibility, and location/hybrid preference?",
        "Current and expected compensation (fixed base + variable)?",
        "Any active offers or competing timelines?",
      ],
      prepGuide: [
        "Keep answers positive, crisp, and transparent on timelines.",
      ],
    },
  ],

  "Data / AI / ML Engineering": [
    {
      roundTitle: "SQL & Python Screen",
      focus: "Window functions, CTEs, Python scripting, and data manipulation",
      expectedQuestions: [
        "Compute rolling 7-day active users and D1/D7/D30 retention cohorts in SQL.",
        "Deduplicate records keeping the latest updated row per user_id.",
        "Find top 3 earners per department using DENSE_RANK().",
        "Gaps & islands: Find users who ordered in 3+ consecutive days or months.",
        "Calculate median, percentiles (PERCENTILE_CONT), and running cumulative totals.",
        "Spot subtle bugs in LEFT JOIN + WHERE filtering (filtering NULL rows accidentally).",
        "Python: Process a 10 GB CSV in chunks without blowing RAM.",
        "Pandas/NumPy: Vectorization vs apply(), handling missing values, groupby transforms.",
        "SQL performance: Covering indexes, partitioning, clustering, avoiding SELECT *.",
        "Explain SCD Type 1, Type 2, and Type 3 dimension tables.",
      ],
      prepGuide: [
        "Always confirm table grain, NULL semantics, and duplicate risk before querying.",
      ],
    },
    {
      roundTitle: "Data Engineering / ML Round",
      focus: "ETL pipelines, Spark/Airflow, warehousing, or modeling trade-offs",
      expectedQuestions: [
        "How do you diagnose and fix data skew, shuffle spill, and OOM in Apache Spark?",
        "Broadcast join vs Sort-Merge join — when does each perform best?",
        "Small files problem in Parquet/Delta Lake and compaction strategies.",
        "Batch vs streaming (Kafka + Flink/Spark Structured Streaming) and watermarks.",
        "Idempotent pipelines, backfills, Airflow DAG retries, and late-arriving data.",
        "Data quality checks: schema drift, freshness SLAs, row counts, anomaly alerts.",
        "ML: Bias-variance trade-off, regularization (L1/L2), overfitting mitigation.",
        "ML: Precision vs Recall vs F1 vs PR-AUC for imbalanced datasets (fraud/churn).",
        "Gradient Boosting (XGBoost/LightGBM) vs Random Forest vs Logistic Regression.",
        "LLMs & RAG: Chunking, embeddings, hybrid search, reranking, evals, hallucination guards.",
      ],
      prepGuide: [
        "Tie answers to volume, latency SLA, idempotency, and cloud compute cost.",
      ],
    },
    {
      roundTitle: "Case / Architecture Round",
      focus: "Schema modeling, data quality checks, latency vs cost design",
      expectedQuestions: [
        "Design a Medallion Lakehouse (Bronze/Silver/Gold) for multi-source e-commerce events.",
        "Design a real-time fraud detection / anomaly alerting pipeline.",
        "How would you cut Snowflake / BigQuery / Databricks spend by 40%?",
        "Design a Feature Store supporting both offline training and low-latency online serving.",
        "Design an A/B test to launch a new ranking/recommendation model.",
        "Design a RAG chatbot over enterprise PDFs with RBAC permissions and citations.",
      ],
      prepGuide: [
        "Clarify KPIs, freshness SLA, governance/PII handling, and failure recovery first.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Business impact, metrics ownership, and stakeholder communication",
      expectedQuestions: [
        "Walk through a pipeline or model that drove measurable business impact.",
        "Tell me about a silent bad-data incident — how did you catch it and prevent repeats?",
        "How do you explain model uncertainty or trade-offs to non-technical leaders?",
        "How do you balance exploratory notebooks vs production-ready reliability?",
      ],
      prepGuide: [
        "Quantify impact in business terms (₹ saved, SLA met, lift in conversion, hours saved).",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Why this data/AI role and team right now?",
        "Notice period, relocation/hybrid flexibility, and expected compensation?",
        "Any active offers or competing timelines?",
      ],
      prepGuide: [
        "Keep answers concise, enthusiastic, and clear on joining timeline.",
      ],
    },
  ],

  "DevOps / Cloud / SRE": [
    {
      roundTitle: "Linux & Networking",
      focus: "OS fundamentals, DNS, TCP/HTTP, load balancing, and debugging",
      expectedQuestions: [
        "Trace every step from typing a URL in a browser to receiving HTTP 200.",
        "A Linux box has 100% CPU / high load average — exact commands to diagnose?",
        "Disk full (`No space left on device`) even though `du` shows free space (deleted open files/inodes).",
        "Explain DNS record types (A, AAAA, CNAME, TXT, MX), TTL, and recursive lookup.",
        "TCP 3-way handshake, FIN/RST, TIME_WAIT, TLS handshake, mTLS.",
        "L4 vs L7 load balancer, reverse proxy, SNI, CORS, keep-alive.",
        "Processes, signals (SIGTERM vs SIGKILL), zombie vs orphan processes, systemd.",
        "Shell scripting: Top 10 IPs generating 5xx errors in an access log.",
        "File permissions, chmod/chown, sticky bit, sudoers, SSH tunneling.",
      ],
      prepGuide: [
        "Practice reading output from top, vmstat, iostat, free, df, lsof, ss, dig, curl -v, journalctl.",
      ],
    },
    {
      roundTitle: "Cloud & Containers",
      focus: "AWS/GCP/Azure, Docker, Kubernetes, IAM, and Terraform IaC",
      expectedQuestions: [
        "Debug Kubernetes pod in CrashLoopBackOff, Pending, OOMKilled, or ImagePullBackOff.",
        "Liveness vs Readiness vs Startup probes, requests vs limits, HPA & Cluster Autoscaler.",
        "How do you shrink a Docker image and harden multi-stage builds (non-root, distroless)?",
        "Kubernetes Services (ClusterIP, NodePort, LoadBalancer), Ingress, and NetworkPolicies.",
        "Terraform state locking, remote backends, workspaces, drift detection, and imports.",
        "VPC architecture: public/private subnets, NAT Gateway, route tables, NACLs vs Security Groups.",
        "IAM least privilege, cross-account roles, IRSA / Workload Identity, secrets management.",
        "Zero-downtime database migrations & schema rollbacks in cloud environments.",
      ],
      prepGuide: [
        "Think default-secure, cost-aware, and rollback-friendly on every design choice.",
      ],
    },
    {
      roundTitle: "CI/CD & Observability",
      focus: "Deployment pipelines, monitoring, alerting, SLOs, and incident triage",
      expectedQuestions: [
        "Blue-Green vs Canary vs Rolling deployment trade-offs & automated rollbacks.",
        "Define SLI, SLO, SLA, Error Budget, and burn-rate alerting.",
        "Design a centralized logging, metrics, and tracing stack (Prometheus, Grafana, OTel, Loki).",
        "How do you eliminate alert fatigue without missing Sev1 outages?",
        "GitOps (ArgoCD) vs push-based CI/CD pipelines and supply-chain signing.",
        "Disaster recovery: RPO vs RTO, multi-AZ vs multi-region failover.",
      ],
      prepGuide: [
        "Anchor answers on MTTR, change failure rate, and blast-radius reduction.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "On-call experience, post-mortems, and reliability trade-offs",
      expectedQuestions: [
        "Walk through a real Sev1 outage and the blameless post-mortem actions you drove.",
        "What repetitive manual toil did you automate and what was the impact?",
        "How do you balance shipping velocity against reliability and security?",
      ],
      prepGuide: [
        "Show calm, methodical incident command and prevention-first thinking.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Comfort with on-call rotation and hybrid schedule?",
        "Notice period, earliest start date, and expected compensation?",
      ],
      prepGuide: [
        "Clarify on-call policy/allowance and platform growth scope.",
      ],
    },
  ],

  "QA / SDET": [
    {
      roundTitle: "Testing & Coding Screen",
      focus: "Basic DSA, scripting (Python/Java), and test case design",
      expectedQuestions: [
        "Design positive, negative, boundary, concurrency & security tests for Login/OTP or Checkout.",
        "Priority vs Severity — 2 examples each of High-Sev/Low-Pri and Low-Sev/High-Pri.",
        "Coding: Balanced parentheses, palindrome check, reverse words, find duplicate elements.",
        "Coding: Parse JSON logs or count status codes from an API response list.",
        "SQL: Validate migration row counts, duplicates, NULLs, and orphan foreign keys.",
        "Equivalence partitioning, boundary value analysis, and state transition testing.",
        "Black-box vs white-box vs grey-box testing, smoke vs sanity vs regression.",
      ],
      prepGuide: [
        "Group test cases clearly: Happy Path, Negative, Boundary, Security, Performance.",
      ],
    },
    {
      roundTitle: "Automation Round",
      focus: "Selenium/Playwright/Cypress, API testing, and CI integration",
      expectedQuestions: [
        "Page Object Model (POM) and resilient locator strategies (data-testid, role).",
        "Implicit vs explicit vs fluent waits in Selenium / auto-waiting in Playwright.",
        "How do you diagnose, quarantine, and permanently fix flaky E2E tests in CI?",
        "Automate REST API tests: auth tokens, schema validation, 4xx/5xx negative paths.",
        "Handling iframes, shadow DOM, popups, file uploads, and dynamic tables.",
        "Parallel test execution, test data isolation, and Dockerized Selenium Grid.",
        "Performance testing basics with JMeter/k6 (throughput, P95 latency, ramp-up).",
      ],
      prepGuide: [
        "Stress fast, deterministic, independent tests with actionable failure screenshots/logs.",
      ],
    },
    {
      roundTitle: "Quality Strategy",
      focus: "Edge-case discovery, regression scoping, and defect triage",
      expectedQuestions: [
        "Release is in 2 hours — how do you pick what to test?",
        "Apply the Testing Pyramid to decide Unit vs Integration vs API vs E2E coverage.",
        "How do you investigate and document an intermittent production bug?",
        "Contract testing (Pact) and mocking external payment/messaging APIs.",
      ],
      prepGuide: [
        "Show risk-based thinking — test critical user/revenue flows first.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Release readiness, cross-team collaboration, and ownership",
      expectedQuestions: [
        "Tell me about the highest-impact bug you caught before it hit production.",
        "How much regression time or manual effort did your automation save?",
        "Describe a conflict with a developer over whether a bug should block release.",
      ],
      prepGuide: [
        "Quantify hours saved, coverage %, and escaped-defect reduction.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Notice period, location/hybrid expectations, and expected CTC?",
        "How do you want your QA/SDET career to grow over the next 2–3 years?",
      ],
      prepGuide: [
        "Stay concise and positive about quality engineering ownership.",
      ],
    },
  ],

  "Security Engineering": [
    {
      roundTitle: "Security Fundamentals",
      focus: "OWASP Top 10, IAM, auth protocols (OAuth2/JWT), and networking",
      expectedQuestions: [
        "Explain SQLi, XSS, CSRF, SSRF, XXE, and IDOR with exact mitigations.",
        "OAuth2 Authorization Code + PKCE flow vs Implicit flow.",
        "Common JWT bugs (alg:none, weak secret, missing exp/aud, token revocation).",
        "Symmetric vs asymmetric crypto, hashing vs encryption, salting & Argon2/bcrypt.",
        "TLS handshake, certificate pinning, HSTS, CSP, SameSite cookies.",
        "RBAC vs ABAC vs ReBAC and least-privilege design.",
      ],
      prepGuide: [
        "Pair every vulnerability with a practical developer-friendly fix.",
      ],
    },
    {
      roundTitle: "Hands-On Threat Scenario",
      focus: "Vulnerability triage, secure code review, or incident response",
      expectedQuestions: [
        "Review a REST API snippet and identify auth bypass, injection, and PII leaks.",
        "An AWS access key or API token leaked in GitHub — walk through containment steps.",
        "500 SAST/DAST findings just fired — how do you prioritize without blocking releases?",
        "Investigate suspicious outbound traffic or brute-force login spikes in logs.",
      ],
      prepGuide: [
        "Prioritize using real exploitability × blast radius, not raw CVSS alone.",
      ],
    },
    {
      roundTitle: "Architecture Review",
      focus: "Zero trust, secrets management, cloud hardening, and compliance",
      expectedQuestions: [
        "Threat-model a multi-tenant SaaS app with file uploads and third-party webhooks.",
        "Harden a cloud/Kubernetes production cluster (IAM, KMS, NetworkPolicy, audit logs).",
        "Design CI/CD security gates (SAST, SCA, secret scanning, SBOM, container signing).",
      ],
      prepGuide: [
        "Cover defense-in-depth, zero trust, auditability, and incident playbooks.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Risk prioritization and partnering smoothly with product teams",
      expectedQuestions: [
        "Tell me about a time engineering pushed back on a security control.",
        "Which metric best reflects whether your security program actually reduced risk?",
      ],
      prepGuide: [
        "Position security as a fast, pragmatic enabler rather than a gatekeeper.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Notice period, on-call/incident response expectations, location, and CTC range.",
      ],
      prepGuide: [
        "Stay transparent on expectations and growth trajectory.",
      ],
    },
  ],

  "Product / Program Management": [
    {
      roundTitle: "Product Sense",
      focus: "User segmentation, problem framing, and MVP prioritization",
      expectedQuestions: [
        "Design a feature to improve onboarding activation for first-time users.",
        "How would you prioritize 5 competing roadmap items with fixed engineering bandwidth?",
        "Critique a product you use weekly — what would you fix or kill first?",
        "Design a referral/loyalty loop for a consumer marketplace in India.",
        "When should you say NO to a loud enterprise customer request?",
      ],
      prepGuide: [
        "Always flow: User Persona -> Pain Point -> Solutions -> MVP Trade-offs -> Metric.",
      ],
    },
    {
      roundTitle: "Execution & Metrics",
      focus: "North-star metrics, funnel diagnostics, A/B testing, and trade-offs",
      expectedQuestions: [
        "DAU dropped 15% overnight — diagnose systematically.",
        "Define north-star, input, and guardrail metrics for a SaaS dashboard or checkout.",
        "How do you design an A/B test (sample size, statistical significance, novelty effect)?",
        "Revenue is up 10% while retention is down 5% — what do you investigate?",
      ],
      prepGuide: [
        "Separate internal causes (release, bug, tracking) from external (seasonality, rivals).",
      ],
    },
    {
      roundTitle: "Stakeholder / Case Round",
      focus: "Cross-functional alignment, roadmap sequencing, and risk handling",
      expectedQuestions: [
        "Two senior leaders want conflicting priorities — how do you align them?",
        "A major launch is slipping 3 weeks — how do you recover scope and communicate?",
        "Manage dependencies across Backend, Mobile, Design, Legal, and Ops.",
      ],
      prepGuide: [
        "Lead with data, explicit trade-offs, risk mitigations, and clear written comms.",
      ],
    },
    {
      roundTitle: "Leadership Round",
      focus: "Past launches, conflict resolution, and measurable business outcomes",
      expectedQuestions: [
        "Walk through a launch you owned from discovery through post-launch impact.",
        "Tell me about a product bet that failed — what did you learn and change?",
        "Describe a hard prioritization decision you made with incomplete data.",
      ],
      prepGuide: [
        "Quantify adoption, retention, revenue, or delivery outcomes.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Why this product domain, notice period, hybrid schedule, and CTC expectations?",
      ],
      prepGuide: [
        "Show clear product curiosity and concise career direction.",
      ],
    },
  ],

  "Marketing / Media / Brand": [
    {
      roundTitle: "Recruiter / Screening",
      focus: "Background, campaign scope, tools, and channel specialization",
      expectedQuestions: [
        "Which channels (Meta, Google Ads, DV360, Programmatic, SEO, CRM) have you owned?",
        "Largest monthly/quarterly budget managed and primary KPIs tracked?",
        "Analytics & reporting stack you use daily (GA4, Looker Studio, Excel, SQL, MMP)?",
      ],
      prepGuide: [
        "Lead with channels, budgets, and concrete ROI/ROAS metrics.",
      ],
    },
    {
      roundTitle: "Domain / Case Round",
      focus: "Media planning, attribution, ROI/ROAS analysis, or audience strategy",
      expectedQuestions: [
        "CPA spiked 25% week-over-week — how do you diagnose and fix it?",
        "Plan a ₹50L launch media mix across awareness, consideration, and conversion.",
        "Last-click vs multi-touch attribution vs geo-holdout incrementality testing.",
        "Creative fatigue, frequency capping, audience overlap, and bidding strategies.",
        "Design a funnel A/B test to lift landing page conversion rate by 15%.",
      ],
      prepGuide: [
        "Tie every budget split back to funnel stage, audience, and measurable KPI.",
      ],
    },
    {
      roundTitle: "Stakeholder Round",
      focus: "Client servicing, cross-team execution, and reporting clarity",
      expectedQuestions: [
        "How do you handle a client unhappy with campaign ROAS?",
        "Coordinate creative, media ops, and analytics under tight launch deadlines.",
      ],
      prepGuide: [
        "Demonstrate structured reporting, calm ownership, and proactive recommendations.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Portfolio walkthrough, commercial impact, and cultural fit",
      expectedQuestions: [
        "Walk through your best campaign from brief to post-campaign learnings.",
        "Tell me about an experiment whose result surprised you.",
      ],
      prepGuide: [
        "Quantify ROAS, CTR, reach, CAC, conversion lift, and retention.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Client timezone/hybrid expectations, notice period, and compensation range?",
      ],
      prepGuide: [
        "Keep answers clear, positive, and concise.",
      ],
    },
  ],

  "Sales / Account Management": [
    {
      roundTitle: "Screening Call",
      focus: "Quota attainment, deal size, cycle length, and market focus",
      expectedQuestions: [
        "Quota attainment across your last 2–4 quarters (exact %)?",
        "Typical ACV/deal size, sales cycle length, and buyer persona?",
        "Outbound vs inbound split and CRM hygiene (Salesforce/HubSpot)?",
      ],
      prepGuide: [
        "Know exact quota %, ARR closed, win rate, and average deal size.",
      ],
    },
    {
      roundTitle: "Roleplay / Pitch Round",
      focus: "Discovery questions, objection handling, and value positioning",
      expectedQuestions: [
        "Run a 10-minute cold discovery call with a skeptical buyer.",
        "Handle: 'We already have a vendor', 'Send me a deck', or 'Too expensive'.",
        "Pitch our product to a VP vs a hands-on manager (differentiate value).",
      ],
      prepGuide: [
        "Ask crisp open-ended discovery questions before pitching features.",
      ],
    },
    {
      roundTitle: "Account Strategy",
      focus: "Pipeline building, forecasting, and executive stakeholder mapping",
      expectedQuestions: [
        "Plan your first 90 days in a brand-new territory.",
        "How do you qualify deals (MEDDIC/BANT) and keep forecast accuracy high?",
        "How do you expand an existing account (upsell/cross-sell) cleanly?",
      ],
      prepGuide: [
        "Show repeatable pipeline math and multi-threaded executive outreach.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Consistency against targets, resilience, and team fit",
      expectedQuestions: [
        "Walk through a complex deal you won — stakeholders, risks, and close.",
        "Walk through a lost deal and what you changed afterward.",
      ],
      prepGuide: [
        "Show coachability, discipline, and customer-centric problem solving.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Fixed vs variable OTE expectations, territory travel, and notice period?",
      ],
      prepGuide: [
        "Ask about quota ramp, accelerators, and average rep attainment.",
      ],
    },
  ],

  default: [
    {
      roundTitle: "Initial Screening",
      focus: "Role alignment, core experience, and expectations",
      expectedQuestions: [
        "Walk me through your background and most relevant experience for this role.",
        "Why are you interested in this role right now?",
        "Which core skill from the JD is your strongest suit — with an example?",
      ],
      prepGuide: [
        "Prepare a crisp 60-second intro linking past outcomes directly to the JD.",
      ],
    },
    {
      roundTitle: "Functional Assessment",
      focus: "Domain problem solving, practical scenario, or portfolio review",
      expectedQuestions: [
        "Walk through a hard problem you solved recently and how you measured success.",
        "How would you approach your first 30–60–90 days in this role?",
        "Given competing urgent tasks with limited time, how do you prioritize?",
      ],
      prepGuide: [
        "Clarify assumptions out loud and explain your reasoning step by step.",
      ],
    },
    {
      roundTitle: "Cross-Functional Round",
      focus: "Collaboration, communication, and execution ownership",
      expectedQuestions: [
        "Describe a time you resolved a conflict across two teams.",
        "How do you keep stakeholders aligned when scope or timelines change?",
        "Share an example where you influenced a decision without formal authority.",
      ],
      prepGuide: [
        "Highlight empathy, clear written updates, and accountability.",
      ],
    },
    {
      roundTitle: "Hiring Manager",
      focus: "Track record, problem-solving mindset, and team fit",
      expectedQuestions: [
        "What achievement from the last year are you proudest of?",
        "Tell me about a mistake you made and what you changed afterward.",
        "What kind of mentorship or autonomy helps you grow fastest?",
      ],
      prepGuide: [
        "Use STAR framing and end every story with a measurable result.",
      ],
    },
    {
      roundTitle: "HR Round",
      focus: "Role expectations, notice period, relocation, compensation discussion, and culture fit",
      expectedQuestions: [
        "Notice period, preferred location/hybrid mode, and compensation expectations?",
        "Do you have any active offers or timelines?",
        "What kind of culture and manager style brings out your best work?",
      ],
      prepGuide: [
        "Stay clear, positive, and prepared with 2 smart questions about the team.",
      ],
    },
  ],
};

export function getRoundCheatSheets(roleCategory?: string): RoundCheatSheet[] {
  if (roleCategory && ROLE_ROUND_CHEAT_SHEETS[roleCategory]) {
    return ROLE_ROUND_CHEAT_SHEETS[roleCategory];
  }
  return ROLE_ROUND_CHEAT_SHEETS.default;
}

export interface ExternalInterviewLink {
  site: string;
  label: string;
  url: string;
  badge: string;
}

const SKILL_DEEP_DIVE_BANK: { re: RegExp; skill: string; questions: string[]; systemDesign?: string }[] = [
  {
    re: /\bjava\b|\bj2ee\b/i,
    skill: "Java",
    questions: [
      "Java: ConcurrentHashMap internal locking (Java 8+ CAS + synchronized bin) vs Collections.synchronizedMap.",
      "Java: CompletableFuture vs virtual threads / ExecutorService for high-throughput I/O.",
      "Java: JVM memory regions, G1GC/ZGC tuning, and diagnosing OOM / high GC pause times.",
    ],
  },
  {
    re: /\bspring\s*boot\b|\bspring\b/i,
    skill: "Spring Boot",
    questions: [
      "Spring Boot: @Transactional propagation/isolation pitfalls (self-invocation proxy bypass, checked exceptions).",
      "Spring Boot: Bean lifecycle, auto-configuration ordering, and Actuator/Micrometer production observability.",
    ],
  },
  {
    re: /\bkafka\b/i,
    skill: "Kafka",
    questions: [
      "Kafka: Diagnosing consumer group lag, rebalancing storms, and partition hot-spotting.",
      "Kafka: Delivery semantics (at-least-once + idempotent producer vs DLQ retry topics).",
    ],
    systemDesign: "Kafka-backed event pipeline: topic partitioning key choice, schema evolution (Avro), ordering guarantees, and replay strategy.",
  },
  {
    re: /\bpython\b|\bfastapi\b|\bdjango\b/i,
    skill: "Python",
    questions: [
      "Python: GIL impact on CPU vs I/O workloads, asyncio event loop internals, and multiprocessing.",
      "Python/API: Memory profiling, generator streaming for large datasets, and FastAPI/Django DB session lifecycle.",
    ],
  },
  {
    re: /\breact\b|\bnext\.?js\b/i,
    skill: "React",
    questions: [
      "React: Reconciliation, fiber scheduling, useMemo/useCallback overuse vs real re-render bottlenecks.",
      "React: Handling race conditions in async data fetching, AbortController, and optimistic UI updates.",
    ],
  },
  {
    re: /\btypescript\b|\bjavascript\b|\bnode\.?js\b/i,
    skill: "TypeScript / JS",
    questions: [
      "JavaScript/Node: Event loop phases (microtasks vs macrotasks), closures, and memory leak patterns.",
      "TypeScript: Discriminated unions, generics constraints, and runtime validation at API boundaries.",
    ],
  },
  {
    re: /\bpostgres|\bmysql\b|\bsql\b|\boracle\b/i,
    skill: "SQL / DB",
    questions: [
      "SQL/DB: Reading EXPLAIN ANALYZE — seq scan vs index-only scan, covering indexes, and lock contention.",
      "SQL: Write a query for top-N per group, retention cohorts, and safe zero-downtime schema migrations.",
    ],
  },
  {
    re: /\bmongodb\b|\bnosql\b|\bdynamodb\b/i,
    skill: "NoSQL",
    questions: [
      "NoSQL: Embedding vs referencing, shard key cardinality, and hot-partition mitigation.",
    ],
  },
  {
    re: /\bredis\b/i,
    skill: "Redis",
    questions: [
      "Redis: Cache stampede/penetration/avalanche fixes, distributed locking (Redlock trade-offs), and eviction policies.",
    ],
  },
  {
    re: /\baws\b|\bazure\b|\bgcp\b|\bcloud\b/i,
    skill: "Cloud",
    questions: [
      "Cloud: IAM least-privilege boundaries, VPC private networking, autoscaling triggers, and cost optimization.",
    ],
    systemDesign: "Multi-AZ/multi-region failover architecture: health checks, RPO/RTO targets, and graceful degradation.",
  },
  {
    re: /\bkubernetes\b|\bk8s\b|\bdocker\b|\bterraform\b/i,
    skill: "Docker / K8s",
    questions: [
      "Kubernetes: Readiness vs liveness probes, CrashLoopBackOff debugging, HPA tuning, and zero-downtime rollouts.",
      "Containers/IaC: Multi-stage Docker images, secret injection, and Terraform state locking/drift handling.",
    ],
  },
  {
    re: /\bgo\b|\bgolang\b/i,
    skill: "Go",
    questions: [
      "Go: Goroutine scheduler (GMP), buffered vs unbuffered channels, select leaks, and context cancellation.",
    ],
  },
  {
    re: /\bc\+\+\b/i,
    skill: "C++",
    questions: [
      "C++: RAII, smart pointers (unique/shared/weak cycle), move semantics, and cache-friendly data layout.",
    ],
  },
  {
    re: /\bpyspark\b|\bspark\b|\bairflow\b|\bsnowflake\b|\bdatabricks\b/i,
    skill: "Data Engineering",
    questions: [
      "Spark: Handling data skew, broadcast vs sort-merge joins, shuffle partitioning, and OOM fixes.",
      "Data Pipelines: Idempotent backfills, SCD Type 2 modeling, and late-arriving event watermarks.",
    ],
  },
  {
    re: /\bllm\b|\bgenai\b|\brag\b|\bnlp\b|\bmachine\s+learning\b|\bpytorch\b|\btensorflow\b/i,
    skill: "AI / ML",
    questions: [
      "ML/GenAI: Offline vs online eval metrics, hallucination/drift detection, and latency vs quality trade-offs.",
      "RAG/Production ML: Chunking/hybrid retrieval, embedding refresh pipelines, and feature store consistency.",
    ],
  },
  {
    re: /\bselenium\b|\bplaywright\b|\bcypress\b|\bqa\b|\bsdet\b/i,
    skill: "QA Automation",
    questions: [
      "Automation: Eliminating flaky tests, page-object design, parallel CI sharding, and contract testing.",
    ],
  },
  {
    re: /\bandroid\b|\bkotlin\b/i,
    skill: "Android",
    questions: [
      "Android: Coroutines/Flow lifecycle safety, Jetpack Compose recomposition, ANR debugging, and offline sync.",
    ],
  },
  {
    re: /\bios\b|\bswift\b/i,
    skill: "iOS",
    questions: [
      "iOS: Swift concurrency (async/await, actors), ARC retain cycles, and main-thread rendering budgets.",
    ],
  },
  {
    re: /\bsecops\b|\bsecurity\b|\bsiem\b|\bsoc\b/i,
    skill: "Security",
    questions: [
      "Security: Incident triage playbook, MITRE ATT&CK detection rules, OWASP Top 10, and false-positive reduction.",
    ],
  },
  {
    re: /\bservicenow\b|\bsalesforce\b|\bsap\b/i,
    skill: "Enterprise Platform",
    questions: [
      "Platform: Governor limits / upgrade-safe customization, integration patterns (REST/SOAP/webhooks), and RBAC design.",
    ],
  },
  {
    re: /\bcollection|\brecovery\b|\bcredit\s+card|\bbfsi\b|\bagency\s+management\b/i,
    skill: "Collections / BFSI",
    questions: [
      "BFSI/Collections: Handling high-risk aging buckets (30/60/90+ DPD) while maintaining RBI/compliance guidelines.",
      "Agency Management: Auditing field vendors, SLA KPIs, escalation handling, and minimizing resolution turnaround.",
    ],
  },
  {
    re: /\bfinance\b|\brisk\b|\bcompliance\b|\baudit\b/i,
    skill: "Risk & Compliance",
    questions: [
      "Risk/Compliance: Walk through a control gap or regulatory finding you identified, quantified, and closed.",
    ],
  },
];

const COMPANY_HIRING_LENS: { re: RegExp; note: string; hmQuestions: string[]; hrQuestion?: string }[] = [
  {
    re: /\bamazon\b|\baws\b/i,
    note: "Amazon Leadership Principles (Customer Obsession, Ownership, Dive Deep, Bias for Action)",
    hmQuestions: [
      "Amazon LP — Dive Deep: Walk through a problem where data contradicted your first assumption and how you uncovered root cause.",
      "Amazon LP — Customer Obsession & Ownership: Share a time you took on a problem outside your remit to protect customer trust.",
      "Amazon LP — Disagree and Commit: Tell me about a decision you disagreed with, how you raised it, and how you executed afterward.",
    ],
    hrQuestion: "Which Amazon Leadership Principle resonates most with your working style — and one you actively work to improve?",
  },
  {
    re: /\bgoogle\b/i,
    note: "Google scale, ambiguity handling & 'Googlyness'",
    hmQuestions: [
      "Google Googlyness: Tell me about working with someone whose perspective or approach clashed with yours — how did you align?",
      "Ambiguity & Scale: Describe a time you scoped a vague problem from scratch and designed for 10x future growth.",
    ],
  },
  {
    re: /\bmicrosoft\b/i,
    note: "Microsoft Growth Mindset & cross-team collaboration",
    hmQuestions: [
      "Growth Mindset: Share a technical failure that changed how you design, test, or review systems today.",
      "Cross-Team Impact: How did you unblock a shared dependency across multiple orgs without direct authority?",
    ],
  },
  {
    re: /\bgoldman\b|\bjpmorgan\b|\bciti\b|\bhsbc\b|\bmorgan\s+stanley\b|\bbarclays\b|\bubs\b|\bsbi\s+card\b/i,
    note: "Financial-grade reliability, auditability & risk controls",
    hmQuestions: [
      "Auditability & Risk: How do you guarantee zero data loss, reconciliation, and compliance traceability in financial workflows?",
      "High-Stakes Incident: Tell me about resolving a sensitive escalation where regulatory or customer trust was on the line.",
    ],
  },
  {
    re: /\boracle\b|\bsap\b|\bsalesforce\b|\bservicenow\b/i,
    note: "Enterprise multi-tenancy, backward compatibility & SLAs",
    hmQuestions: [
      "Multi-Tenant Safety: How do you roll out schema or API changes without breaking existing enterprise customers?",
    ],
  },
  {
    re: /\bflipkart\b|\bphonepe\b|\bswiggy\b|\brazorpay\b|\bmeesho\b|\bpaytm\b/i,
    note: "Peak India traffic spikes (Big Billion / IPL / festival scale)",
    hmQuestions: [
      "Burst Traffic: How would you keep latency & checkout accuracy stable during a sudden 20x peak sale/order spike?",
    ],
  },
  {
    re: /\batlassian\b/i,
    note: "Atlassian values & async written collaboration",
    hmQuestions: [
      "Atlassian Values — Open Company, No Bullshit: Share a time you gave candid feedback or shared bad news early.",
    ],
  },
];

function _hashString(input: string): number {
  let h = 2166136261;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

function _rotate<T>(arr: T[], seed: number): T[] {
  if (arr.length <= 1) return arr;
  const shift = seed % arr.length;
  return [...arr.slice(shift), ...arr.slice(0, shift)];
}

function _cleanShortRole(jobTitle: string): string {
  return (jobTitle || "Software Engineer")
    .split(/[,|\-–—(]/)[0]
    .replace(/\b(I|II|III|IV|V|1|2|3|4|IN|India|Remote|Hybrid)\b/gi, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 42) || "Software Engineer";
}

export function getExternalInterviewLinks(
  companyName: string,
  jobTitle?: string
): ExternalInterviewLink[] {
  const company = (companyName || "").trim();
  const shortRole = _cleanShortRole(jobTitle || "");
  const qBase = `"${company}" "${shortRole}"`;
  return [
    {
      site: "Glassdoor",
      label: `Glassdoor`,
      badge: "Experiences",
      url: `https://www.google.com/search?q=${encodeURIComponent(`site:glassdoor.co.in ${qBase} interview questions`)}`,
    },
    {
      site: "AmbitionBox",
      label: `AmbitionBox`,
      badge: "India Qs",
      url: `https://www.google.com/search?q=${encodeURIComponent(`site:ambitionbox.com ${qBase} interview questions`)}`,
    },
    {
      site: "GeeksforGeeks",
      label: `GeeksforGeeks`,
      badge: "Rounds",
      url: `https://www.google.com/search?q=${encodeURIComponent(`site:geeksforgeeks.org "${company}" interview experience ${shortRole}`)}`,
    },
    {
      site: "LeetCode",
      label: `LeetCode`,
      badge: "Coding",
      url: `https://www.google.com/search?q=${encodeURIComponent(`site:leetcode.com/discuss "${company}" ${shortRole}`)}`,
    },
  ];
}

export interface JobCheatSheetResult {
  rounds: RoundCheatSheet[];
  matchedSkills: string[];
  companyLensNote: string | null;
  externalLinks: ExternalInterviewLink[];
}

export function getJobSpecificCheatSheets(opts: {
  companyName: string;
  jobTitle?: string;
  roleCategory?: string;
  skills?: string[];
  description?: string;
  experienceLabel?: string | null;
}): JobCheatSheetResult {
  const base = getRoundCheatSheets(opts.roleCategory);
  const company = (opts.companyName || "Company").trim();
  const title = (opts.jobTitle || opts.roleCategory || "this role").trim();
  const combinedText = `${title} ${(opts.skills || []).join(" ")} ${(opts.description || "").slice(0, 3500)}`;
  const seed = _hashString(`${company}|${title}|${(opts.skills || []).join(",")}`);

  const matchedSkills: string[] = [];
  const skillTechQs: string[] = [];
  const skillDesignQs: string[] = [];

  for (const entry of SKILL_DEEP_DIVE_BANK) {
    if (entry.re.test(combinedText)) {
      matchedSkills.push(entry.skill);
      skillTechQs.push(...entry.questions);
      if (entry.systemDesign) skillDesignQs.push(entry.systemDesign);
    }
  }

  const companyLens = COMPANY_HIRING_LENS.find((c) => c.re.test(company)) || null;
  const expTag = opts.experienceLabel ? ` (${opts.experienceLabel})` : "";
  const isSeniorOrLead = /\b(senior|sr\.?|staff|principal|lead|architect|manager|mgr|director|head)\b/i.test(title);

  const rounds: RoundCheatSheet[] = base.map((rnd, idx) => {
    const lowTitle = rnd.roundTitle.toLowerCase();
    // Deterministic per-job ordering so two jobs never show the exact same list order
    let questions = _rotate([...rnd.expectedQuestions], seed + idx * 7);
    const prepGuide = [...rnd.prepGuide];

    if (idx === 0) {
      // Round 1: weave role-specific opening prompt at top
      const roleFocusPrompt =
        matchedSkills.length > 0
          ? `[${company} · ${title}] Expect screening problems touching ${matchedSkills.slice(0, 3).join(", ")}.`
          : `[${company} · ${title}] Review core fundamentals tied directly to the responsibilities in this JD.`;
      questions = [roleFocusPrompt, ...questions];
    }

    if (idx === 1 && skillTechQs.length > 0) {
      questions = [...skillTechQs, ...questions];
      prepGuide.unshift(
        `Prioritize hands-on depth in ${matchedSkills.slice(0, 4).join(", ")} — directly referenced in this ${company} posting.`
      );
    }

    if ((lowTitle.includes("design") || lowTitle.includes("case") || idx === 2) && skillDesignQs.length > 0) {
      questions = [...skillDesignQs, ...questions];
    }

    if (isSeniorOrLead && idx === 2) {
      questions = [
        `Role-level deep dive${expTag}: Architecture trade-offs, mentoring others, and owning production SLAs for ${title}.`,
        ...questions,
      ];
    }

    if (lowTitle.includes("hiring manager") || (idx === 3 && !lowTitle.includes("hr"))) {
      const hmExtras: string[] = [];
      if (companyLens) {
        hmExtras.push(...companyLens.hmQuestions);
        prepGuide.unshift(`Company lens: ${companyLens.note}.`);
      }
      hmExtras.push(`Why ${company} specifically for "${title}"${expTag}, and what impact do you target in your first 90 days?`);
      questions = [...hmExtras, ...questions];
    }

    if (lowTitle.includes("hr")) {
      const hrExtras: string[] = [];
      if (companyLens?.hrQuestion) hrExtras.push(companyLens.hrQuestion);
      hrExtras.push(`Confirm readiness for ${company}'s location/workplace expectations and timeline for "${title}".`);
      questions = [...hrExtras, ...questions];
    }

    return {
      roundTitle: rnd.roundTitle,
      focus:
        idx === 1 && matchedSkills.length > 0
          ? `${matchedSkills.slice(0, 4).join(" • ")} + ${rnd.focus}`
          : rnd.focus,
      expectedQuestions: Array.from(new Set(questions)),
      prepGuide: Array.from(new Set(prepGuide)),
    };
  });

  return {
    rounds,
    matchedSkills: matchedSkills.slice(0, 6),
    companyLensNote: companyLens?.note ?? null,
    externalLinks: getExternalInterviewLinks(company, title),
  };
}
