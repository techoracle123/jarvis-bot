"""Teaching mode: answer spoken classroom questions naturally and audibly.

While teaching, Adesuwa answers questions out loud, then returns to quiet
listening (listen-only) unless the user says otherwise. The knowledge base is
small and explicit; unknown questions get an honest "I don't know" rather than
a fabricated answer.
"""

from __future__ import annotations

from dataclasses import dataclass

from .session import Mode

# Small, explicit knowledge base. Keys are upper-case acronyms or terms.
KNOWLEDGE = {
    "OSR": (
        "Open Source Robotics. It refers to robot hardware and software whose "
        "designs and code are published openly, so anyone can study, modify, "
        "and redistribute them. In a classroom it usually means platforms such "
        "as ROS-based kits where the schematics and firmware are available."
    ),
    "ROS": "Robot Operating System: a set of software libraries and tools for building robot applications.",
    "API": "Application Programming Interface: a defined way for one program to ask another program for data or an action.",
    "HTTP": "HyperText Transfer Protocol: the rules browsers and servers use to request and deliver web pages.",
    "HTTPS": "HTTP Secure: HTTP wrapped in TLS encryption so the exchange is private and tamper-evident.",
    "CPU": "Central Processing Unit: the part of a computer that executes program instructions.",
    "GPU": "Graphics Processing Unit: a processor specialised for parallel maths, used for graphics and machine learning.",
    "RAM": "Random Access Memory: fast, volatile working memory that loses its contents when power is removed.",
    "ROM": "Read Only Memory: non-volatile memory that keeps its contents without power.",
    "SQL": "Structured Query Language: the standard language for asking questions of relational databases.",
    "SSH": "Secure Shell: an encrypted protocol for logging into and controlling a remote machine.",
    "DNS": "Domain Name System: the service that translates names like example.com into IP addresses.",
    "VPN": "Virtual Private Network: an encrypted tunnel that makes a remote network look local.",
    "IDE": "Integrated Development Environment: an editor with built-in build, debug and test tools.",
    "OOP": "Object Oriented Programming: organising code into objects that bundle data and behaviour.",
    "CRUD": "Create, Read, Update, Delete: the four basic operations on stored data.",
    "REST": "Representational State Transfer: a style of web API that uses standard HTTP methods on resources.",
    "JSON": "JavaScript Object Notation: a plain-text format for structured data.",
    "CI/CD": "Continuous Integration and Continuous Delivery: automatically testing and releasing every change.",
    "TDD": "Test Driven Development: writing a failing test first, then the smallest code that passes it.",
    "DRY": "Don't Repeat Yourself: a principle that says each piece of knowledge should have one clear home.",
    "KISS": "Keep It Simple, Stupid: prefer the simplest design that works.",
    "SOLID": "Five object-oriented design principles: Single responsibility, Open-closed, Liskov, Interface segregation, Dependency inversion.",
    "AI": "Artificial Intelligence: software that performs tasks we usually associate with human intelligence.",
    "ML": "Machine Learning: AI that improves from data rather than following only hand-written rules.",
    "NLP": "Natural Language Processing: teaching computers to understand and produce human language.",
    "IoT": "Internet of Things: ordinary objects with sensors and network connections.",
    "CLI": "Command Line Interface: controlling a program by typing commands instead of clicking.",
    "GUI": "Graphical User Interface: controlling a program with windows, icons and pointers.",
    "URL": "Uniform Resource Locator: the address of a resource on the web.",
    "HTML": "HyperText Markup Language: the markup language that describes web page structure.",
    "CSS": "Cascading Style Sheets: the language that controls how web pages look.",
    "ACID": "Atomicity, Consistency, Isolation, Durability: the guarantees a reliable database transaction provides.",
    "BIG O": "Big O notation: a way to describe how an algorithm's cost grows with input size.",
    "STACK": "A Last-In-First-Out data structure, and also a colloquial term for a set of layered technologies.",
    "QUEUE": "A First-In-First-Out data structure: the first item added is the first removed.",
}

_QUESTION_PREFIXES = ("what is", "what are", "what does", "explain", "define", "tell me about", "who is", "why is", "how does")


@dataclass
class TeachingAnswer:
    question: str
    answer: str
    spoken: str
    matched_term: str | None
    known: bool
    return_to_listen_only: bool = True

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "matched_term": self.matched_term,
            "known": self.known,
            "return_to_listen_only": self.return_to_listen_only,
        }


class TeachingEngine:
    def __init__(self, knowledge: dict[str, str] | None = None):
        self.knowledge = dict(knowledge or KNOWLEDGE)
        self.active = False
        self.questions_answered = 0
        self._return_mode: Mode | None = Mode.LISTEN_ONLY

    def start(self, return_mode: Mode = Mode.LISTEN_ONLY) -> None:
        self.active = True
        self._return_mode = return_mode

    def stop(self) -> None:
        self.active = False

    def answer(self, question: str) -> TeachingAnswer:
        q = " ".join(str(question).strip().split())
        term = self._match_term(q)
        if term:
            text = self.knowledge[term]
            known = True
        else:
            text = self._fallback(q)
            known = False
        self.questions_answered += 1
        spoken = self._spoken_form(term, text, known)
        return TeachingAnswer(
            question=q,
            answer=text,
            spoken=spoken,
            matched_term=term,
            known=known,
            return_to_listen_only=True,
        )

    def _match_term(self, question: str) -> str | None:
        upper = question.upper()
        # Exact acronym match first.
        for term in sorted(self.knowledge, key=len, reverse=True):
            if term.upper() in upper:
                return term
        return None

    def _fallback(self, question: str) -> str:
        lowered = question.lower()
        if any(lowered.startswith(p) for p in _QUESTION_PREFIXES):
            topic = question.split(" ", 2)[-1].strip(" ?")
            return (
                f"I do not have a stored explanation for {topic or 'that'} yet. "
                "I can explain a stored acronym or concept if you ask about one."
            )
        return (
            "I heard your question but I do not have a stored answer for it. "
            "In teaching mode I answer from a small explicit knowledge base."
        )

    def _spoken_form(self, term: str | None, text: str, known: bool) -> str:
        if known and term:
            return f"{term}: {text}"
        return text

    def finish_answer(self) -> Mode | None:
        """Return the mode to resume after answering, or None to stay put."""
        return self._return_mode if self.active else None
