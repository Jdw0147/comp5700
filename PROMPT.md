# Prompts

These are the prompts used with `google/gemma-3-1b-it`. `{DOCUMENT_TEXT}` is replaced with one requirement (recommendation) of the document.

## zero-shot

```text
You are a security analyst reading part of a security requirements document (a CIS Docker Benchmark).
Task: identify the key data elements (KDEs) in the text. A key data element is a security-relevant item, setting, component or artifact that the requirements are about, for example "container user", "base image" or "HEALTHCHECK instruction". For each key data element, list the requirements in the text that apply to it. One key data element can have several requirements.

Use exactly this format and nothing else:
ELEMENT: <name of the key data element>
REQUIREMENTS:
- <requirement 1>
- <requirement 2>

Document text:
"""
{DOCUMENT_TEXT}
"""
```

## few-shot

```text
You are a security analyst reading part of a security requirements document (a CIS Docker Benchmark).
Task: identify the key data elements (KDEs) in the text. A key data element is a security-relevant item, setting, component or artifact that the requirements are about, for example "container user", "base image" or "HEALTHCHECK instruction". For each key data element, list the requirements in the text that apply to it. One key data element can have several requirements.

Use exactly this format and nothing else:
ELEMENT: <name of the key data element>
REQUIREMENTS:
- <requirement 1>
- <requirement 2>

Here are two examples of the expected input and output.

Example 1
Document text:
"""
4.1 Ensure that a user for the container has been created. Containers should run as a non-root user. Add a USER instruction to the Dockerfile.
"""
ELEMENT: container user
REQUIREMENTS:
- Create a user for the container
- Run the container as a non-root user
- Add a USER instruction to the Dockerfile

Example 2
Document text:
"""
4.6 Ensure that HEALTHCHECK instructions have been added to container images. 4.9 Ensure that COPY is used instead of ADD in Dockerfiles.
"""
ELEMENT: HEALTHCHECK instruction
REQUIREMENTS:
- Add a HEALTHCHECK instruction to container images
ELEMENT: COPY and ADD instructions
REQUIREMENTS:
- Use COPY instead of ADD in Dockerfiles

Now do the same for this document text.
Document text:
"""
{DOCUMENT_TEXT}
"""
```

## chain-of-thought

```text
You are a security analyst reading part of a security requirements document (a CIS Docker Benchmark).
Task: identify the key data elements (KDEs) in the text. A key data element is a security-relevant item, setting, component or artifact that the requirements are about, for example "container user", "base image" or "HEALTHCHECK instruction". For each key data element, list the requirements in the text that apply to it. One key data element can have several requirements.

Think step by step:
Step 1: Read the text and find each requirement or recommendation.
Step 2: For each requirement, decide what security-relevant item it is about.
Step 3: Group requirements that are about the same item under one key data element.
Step 4: Give each key data element a short name.

First write your short reasoning after the word REASONING:. Then write FINAL ANSWER: followed by the result in this format:
ELEMENT: <name of the key data element>
REQUIREMENTS:
- <requirement 1>
- <requirement 2>

Document text:
"""
{DOCUMENT_TEXT}
"""
```
