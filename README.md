# Spectre Studio

**A local AI desktop app for studying, general questions, and coding.** Ask questions about your notes and PDFs, and Spectre Studio shows the passages it used, with file names and PDF page numbers. Choose Ask anything in Chat for open-ended conversation, or Code for programming help. Chats, documents, and model responses stay on your computer. Going online is optional: web search, and the mail and calendars you connect to the Planner.

I built it because hunting through a semester's worth of PDFs for one formula or definition was slow. Spectre Studio turns that into a few seconds.

![Spectre Studio answering a question from the sample notes, with a source passage expanded](docs/screenshot.png)

## What it does

- **Searches your own documents.** Reads PDF, TXT and Markdown files, splits them into passages, and finds the ones that match your question by meaning, not only by keywords.
- **Cites your notes in Chat.** Each grounded answer lists the passages it used, and you can expand them to read the original text. If your notes don't cover the question, it says so instead of guessing.
- **Reads text inside images.** Many lecture PDFs have formulas embedded as pictures. Spectre Studio runs OCR on those images and tags the results with their PDF page, so they're searchable too.
- **Organizes by course and library.** One folder per class, and libraries that group classes. By default Chat searches **All libraries**, every indexed course at once, so a question that fits no one class still finds its notes, and each citation names its course. Pick a library or a course to narrow the search. If a file name in your question fits more than one file, Spectre Studio asks which one you mean.
- **Two study modes in Chat,** under **Use my library**:
  - **Explain:** answers questions using only what's in your documents.
  - **Solve:** walks through a worked solution step by step, using the methods and formulas from your notes, then shows how to check the answer on a TI-84. The math comes from built-in calculation tools rather than the language model, so the numbers are reliable.
- **Fast updates.** Spectre Studio fingerprints each file and only processes notes that are new or changed, so updating the index after adding one PDF takes seconds instead of minutes.
- **Formatted math.** LaTeX formulas in answers are drawn with [KaTeX](https://katex.org) 0.19.1 (MIT license), which is included in `vendor/katex`, so nothing loads from the internet.
- **Bundled icons.** The interface uses [Lucide](https://lucide.dev) 1.79.0 icons (ISC license, see `vendor/lucide`), built into the page.
- **Dashboard.** Pick a library and go straight to asking or solving. The status strip shows the model backend, Chat model, notes index, OCR, and the last index check. GPU gauges show memory use, and library and course meters show indexed passage counts.
- **Run details.** Chat shows how cited passages matched your question. Chat and Code show answer time, time to first word, writing speed, and token use when available. Code also shows file references, tool activity, and the read-only tool budget. At narrow widths, run details fold into the answer.
- **Ask anything.** Chat also answers open-ended questions with your local model, without searching your notes, an index or a model with tool use. New chats start this way; choose **Use my library** for answers from your notes. **Start fresh** starts a new context for the model and keeps the earlier messages on screen. The old General conversation is in the chat history as **General**. Chats are stored locally and ignored by Git.
- **Documents and saved chats.** Browse documents by course or indexing status, and search saved chat titles to reopen a conversation in Chat or Code.
- **Learn.** Type a topic and your Chat model teaches it from your notes in 3 or 5 short steps, each with an explanation, a simple diagram, an example and a common mistake. You can read a step while the next is written. Every paragraph quotes the note it came from, and is left out if those words aren't really there. The explanations can still be wrong, so check the page when it matters. Lessons are saved on your PC.
- **Settings.** Pick the page and course Spectre Studio starts with, the text size, and what new lessons and quizzes start with. Web search, mail and calendar accounts are here too. You can see what's saved on your PC, and delete lessons and quizzes you don't need anymore.
- **Quiz.** Make a multiple-choice quiz from a library, a course or chosen files, on a topic or on everything. Your Chat model writes it, and a question is kept only if the words it quotes are really in your notes. See the answer after each question or at the end, open the page it came from, retake a quiz, or practice what you missed. Quizzes and scores stay on your PC.
- **Progress.** See how your finished quizzes are going: your score on each try, how each course is doing, and the notes you missed most, with one click to quiz yourself on them. Filter by course or time, and open any past try to review it. The Dashboard shows a short version.
- **Projects.** Each project keeps its own conversation. You choose which library or course notes its replies may use, and can save a reply as a Markdown or text file in the project's output folder, with a preview first and a backup before anything is replaced.
- **Planner.** Tasks with reminders, shown as Windows notifications while the app is open. You can connect iCloud, Gmail or Hotmail mail, which is read-only: nothing is marked read, moved, sent or deleted. Your local model looks for events and deadlines in new mail and suggests them, and nothing is added until you click. **Coming up** shows the next two weeks from iCloud Calendar and Google Calendar. Google Calendar is read-only, and iCloud changes only when you click. Passwords and calendar addresses are kept in Windows Credential Manager.
- **Ratings.** Give an answer a thumbs up or down, and the Engine page shows how each model is doing. It can suggest a new model order but never changes it by itself. Ratings stay on your PC, and you can export or clear them.
- **Engine page.** Every chat model installed in LM Studio is found automatically, with its size, build and what it reports it can do (vision, tool use). Choose a model for Chat, Image questions, the Code assistant, the Planner (which reads mail in the background) and Hard questions; choosing never loads anything. Load and Eject always ask first and say what will be unloaded. Mark a model **Keep loaded** (for example your editor's autocomplete model) and loading another model never unloads it. Features check capabilities, never model names.
- **Automatic models.** Set any of those roles to **Automatic** and give it a preferred order of models. When a question needs that role, Spectre Studio uses the first model in the list that can do the job (an image needs vision) and fits in memory (graphics memory plus RAM, less some kept free). If it isn't loaded yet, it's loaded, unloading only what must go, largest first. A model lower in the list is used only when the ones above it can't do the job or can't fit. The answer says which model it's loading and why. Keep loaded models are never unloaded, the Planner's background mail checks never unload anything, and a role set to one specific model still asks first. Opening the Code page or attaching an image starts loading early. **Think harder** in Chat and Projects sends one question to the Hard questions model, and **Retry with the stronger model** under an answer asks it again that way, keeping both answers.
- **Model controls that ask first.** Chat's **Model** field picks a model for this session, and **Make default** saves it as Chat's default. The Load dialog lists every other loaded model with a checkbox, so you choose exactly what gets unloaded. If Chat's model was unloaded, your question is kept and **Load…** sends it once the model is ready. The sidebar shows which model Chat and Code use and whether each is loaded, as LM Studio reports it, including changes you make there.
- **Code page.** A coding assistant for any programming work. Without a folder it's a coding chat with code attachments, highlighting and Copy. Choose a folder and, with a model that reports tool use, it reads files with path and line references. The permission level is visible: **Read-only**, **Ask before editing** (a diff you Apply, with a backup and Undo) or **Ask before running** (one program at a time, never a shell, only when you click Run once).
- **Web search, on your own PC.** Once SearXNG is set up, web search is on in Projects, Code and Chat's Ask anything. Like a cloud assistant, the model decides for each question whether it needs the web (recent events, versions, prices) or can answer from what it knows, and it searches only then. Untick **Web search** to keep a question offline, or turn on **Ask before each search** in Settings to approve or edit every search phrase first. The phrase is written from your question alone, and only that phrase goes out, through [SearXNG](https://docs.searxng.org) running in Docker Desktop on your PC, which asks the public search engines for you. Your question, the conversation, your notes and memories stay on your PC. There's no key, no account and no monthly limit. Answers cite web results as [W1], [W2], mark what came from the web and what is general knowledge, and keep the sources with the answer, in the saved chat or the project. It works with any model, including ones without tool use.
- **Indexing progress.** While the index updates, one percentage covers both reading pages and embedding passages. You also see which file and page it's on, or how many passages are done.
- **Local first.** No API keys, no Spectre Studio account, and models always run on your PC. Two optional features go online. Web search sends only the search phrase, and only once you set up SearXNG. The Planner connects only to the mail and calendar accounts you add.

## How it works

Spectre Studio uses **retrieval-augmented generation (RAG)** for answers grounded in your notes. Ask anything sends your question and recent messages from the current context to the local model. The study pipeline works as follows.

1. **Ingest** (`ingest.py`): reads every file in `notes/<course>/`, extracts the text (plus OCR text from PDF images via Tesseract), and splits it into passages tagged with course, file and page.
2. **Embed and store:** each passage is turned into a vector with the Nomic Embed v1.5 model, running on an NVIDIA GPU through PyTorch CUDA, and saved in a local ChromaDB database.
3. **Update incrementally:** each PDF is fingerprinted (SHA-256), so unchanged files reuse their cached text and OCR. Only new or changed passages are embedded, and passages from deleted files are removed. The database is labeled with the embedding model that built it, so switching models triggers a full rebuild instead of mixing incompatible vectors. An update with no changes takes seconds.
4. **Retrieve (hybrid search):** passages from the selected course or library, or only the file your question names, are ranked by meaning (your question is embedded the same way and compared in ChromaDB) and by exact words (BM25 keyword search), then merged with weighted reciprocal rank fusion. The part of the question that asks for something counts most, so the story in a word problem doesn't crowd out the method. When a typed note and an OCR passage match about equally, the typed note comes first. The keyword ranking is built from the stored passages at question time, so it always matches the current index.
5. **Answer:** the passages go to a language model running in LM Studio, which writes an answer that cites them as [1], [2] and so on.
6. **Interface** (`study_chat.py`, `study_chat.html`, `study_app.pyw`): a small local web server and HTML interface, opened in its own desktop window with pywebview.

## Tech stack

Python 3.12 · ChromaDB · sentence-transformers (Nomic Embed v1.5) · PyTorch with CUDA · LM Studio local server · Tesseract OCR · pypdf · pywebview

**Tested on:** Windows 11 with a Radeon RX 7900 XT for the chat model and an RTX 3060, which runs the embedding model and also holds part of the chat model when LM Studio splits it across both GPUs.

## Benchmarks

User-measured on my PC (RTX 3060 + RX 7900 XT, LM Studio Vulkan), using a Solve-mode question asking for a 95% confidence interval for a proportion (n=120, x=54):

| Model | Answer time | Notes |
| --- | --- | --- |
| Qwen3.8 27B | ~35-41 s | Correct; cited the typed formula note; numbers from tools |
| GPT-OSS 20B | ~15-20 s | Correct interval; before the tool showed the standard error, it made one up |
| Flint | ~490 s | Correct, but about 7,000 words of reasoning |

With Qwen split across both GPUs, generation ran at about 42 tokens/s (about 35 s total answer time). On the 7900 XT alone, it ran at about 25 tokens/s (about 63 s). Answer time also depends on how long the model reasons.

## Setup

**You'll need:** Windows, Python 3.12, an NVIDIA GPU (recommended for speed), [LM Studio](https://lmstudio.ai/) with at least one chat model downloaded (any model works; one that reports tool use is needed for Solve's calculator checks and for Code page folders), and optionally [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) for reading text in PDF images.

1. Clone the repo and open a terminal in its folder:
   ```
   git clone https://github.com/JJSpectre/spectre-studio.git
   cd spectre-studio
   ```
2. Create a virtual environment and install the packages. Install PyTorch first, with CUDA support:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128
   pip install -r requirements.txt
   ```
3. Add your documents, one folder per course. To try it first, copy the `AUTO-101` folder from `sample-notes` into a new `notes` folder. It has two short sample notes on brakes and check engine codes, plus starter questions.
   ```
   notes\
       COURSE-1\
           chapter-1.pdf
           my-notes.txt
       COURSE-2\
           ...
   ```
4. In LM Studio, load a chat model and turn on the **Local Server** (port 1234).
5. Double-click **Setup Spectre Studio.cmd** once. It builds **SpectreStudio.exe** (a small launcher with the app's icon) and creates **Spectre Studio** shortcuts on your desktop and in the Start Menu. To pin the app, right-click its taskbar button while it's open and choose **Pin to taskbar**. If you move the rag-study folder, run Setup again.
6. Open Spectre Studio from the shortcut, go to the **Knowledge Libraries** page and click **Update index** to build the search database. If some PDF images were skipped, **Documents** offers **Retry skipped pages**, which renders those pages and reads them with OCR. Update index doesn't do this by itself, so it stays fast.
7. Optionally open **Engine** to choose a default model for each feature. With one model loaded, Spectre Studio uses it.
8. Optionally, for web search: install [Docker Desktop](https://www.docker.com/products/docker-desktop/) (WSL 2), open it once, then on the **Engine** page click **Set up SearXNG…**. It asks before downloading the official SearXNG image (about 101 MB, pinned to one version), creates a container that only your PC can reach (`127.0.0.1:8888`), and keeps its settings in your Windows profile. Web search is then on, and Spectre Studio starts SearXNG when a search needs it.

## Libraries

A library groups courses so you can search them together. On the **Knowledge Libraries** page, click **Create library**, give it a name, a category and an optional description, and tick the indexed courses that belong to it. On a library's card, the pencil edits it and the **⋮** button deletes it. You can search, sort and filter the list, and show it as a grid or a list. A library can start empty, but it can't be searched until it has an indexed course.

Libraries are saved in `libraries.toml`, which you can also edit by hand. To start that way, copy `libraries.sample.toml` and name the copy `libraries.toml`. Each library is one `[[library]]` section:

```toml
[[library]]
id = "automotive"
name = "Automotive"
category = "Engineering & Trades"
description = "Brakes, check engine codes and other shop notes."
courses = ["AUTO-101"]
```

The `id` is permanent (lowercase letters, digits and hyphens). Libraries made in the app get one automatically. The `name` can change at any time. The `category` and `description` (one line, up to 160 characters) are optional. The app's own categories have their own icon and color, and any other category gets a tag. After a hand edit, reopen Spectre Studio or click **Update index** to see your changes.

- Grouping never moves notes or re-indexes anything. Deleting a library only removes the grouping.
- Saving in the app rewrites `libraries.toml` and removes any comments in it. The app asks before it does that. `libraries.toml.bak` holds only the version from just before the last save, so the next save replaces it. If the file changed since the page loaded it, or has a mistake in it, the app won't save over it.
- Courses in no library appear under **Unsorted**, where you search them one at a time.
- `libraries.toml` and its backup stay out of Git, so your course names stay private.

## Starter questions

Each course can have its own starter cards on the welcome screen. Put a file named `starters.toml` in the course folder, with one `[[card]]` section per card:

```toml
[[card]]
title = "Review a concept"
detail = "How disc brakes work"
question = "How does a disc brake slow a wheel?"
```

Reopen Spectre Studio or click **Update index** to see your changes. Courses without this file show no cards. Everything under `notes` stays out of Git, so your own cards stay private.

## Notes on accuracy

- OCR can misread math symbols. For formulas you rely on, keep a typed version in a `.txt` file in the course folder. Spectre Studio prefers typed text over OCR when both exist.
- Answers are only as good as the documents behind them. Use the source passages to check anything important against the original.

## How this was built

I designed Spectre Studio, tested it on my own hardware, and directed every change, working with AI coding assistants to write and review much of the code. I'm studying Computer Science (AI-Assisted Software Engineering) at UNC Charlotte, and this project is how I learned RAG, embeddings, vector databases and local LLM tooling hands-on.

## Development status

**Saved memories** in Chat's options menu lets you save, edit and delete memories in the current Windows user's local app data. Ask anything uses a bounded amount of saved memory in replies. **Start fresh** starts a new conversation context and keeps saved memories available.

As of December 25, 2026, Chat and General are one page on `main`. All 696 Python tests passed, along with the related page tests at 1360×860 and 690×510 with a fake model, except two model-menu page tests that were already failing. The combined page hasn't been checked yet in the desktop app, with a real model or with a real web search.
