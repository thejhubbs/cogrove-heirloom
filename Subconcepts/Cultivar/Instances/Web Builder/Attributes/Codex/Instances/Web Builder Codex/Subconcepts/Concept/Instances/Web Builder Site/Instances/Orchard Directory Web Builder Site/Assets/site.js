"use strict";

// A page is served as it is, and holds nothing of its `@Grove` until this file
// asks. It marks what it reads and what it sends on its own elements:
//
//   <ul data-read="groves" data-each="groves">
//     <template><li><a data-href="address" data-field="name"></a></li></template>
//     <li data-failed hidden>No <code>@Grove</code> could be listed.</li>
//   </ul>
//
//   <form data-send="note" data-sent="Thank you.">
//     <input name="name">
//     <button>Send</button>
//     <p data-outcome></p>
//   </form>
//
// `data-read` and `data-send` each name a route by its slug. A container that
// reads takes one copy of its template for what the route returned, or one
// for each item under the key `data-each` names. A form sends its fields as
// JSON, by their names.

// What `@Web Builder Route Server` answered, or an error that holds the word it gave.
async function answerOf(response) {
	const answer = await response.json().catch(() => ({}));
	if (!response.ok) {
		throw new Error(answer.error || "");
	}
	return answer;
}

async function readRoute(slug, { values = {} } = {}) {
	const query = new URLSearchParams(values).toString();
	return answerOf(await fetch(`/api/${slug}${query ? `?${query}` : ""}`));
}

async function sendToRoute(slug, { fields }) {
	return answerOf(
		await fetch(`/api/${slug}`, {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify(fields),
		}),
	);
}

// A row a `@Visitor` wrote may hold any text, so a link takes a web address
// alone, and a field is written as text and never as markup.
function webAddress(value) {
	if (typeof value !== "string" || !value) {
		return null;
	}
	try {
		const url = new URL(value, location.href);
		return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
	} catch {
		return null;
	}
}

function fill(copy, { item }) {
	for (const slot of copy.querySelectorAll("[data-field]")) {
		slot.textContent = item[slot.dataset.field] ?? "";
	}
	for (const link of copy.querySelectorAll("[data-href]")) {
		const address = webAddress(item[link.dataset.href]);
		if (address) {
			link.href = address;
		} else {
			link.removeAttribute("href");
		}
	}
}

// The directory keeps the order of `@Orchard Py Module Wrapper - orchard_groves`.
// Only the serving copy can share its name with another row.
function directoryRows(groves) {
	const [serving, ...others] = groves;
	if (!others.some((grove) => grove.name === serving.name)) {
		return groves;
	}
	return groves.map((grove, index) =>
		grove.name === serving.name ? { ...grove, role: index === 0 ? "Directory" : "Development" } : grove,
	);
}

function show(container, { marked }) {
	const element = container.querySelector(`[${marked}]`);
	if (element) {
		element.hidden = false;
	}
}

async function readInto(container) {
	const template = container.querySelector("template");
	try {
		const answer = await readRoute(container.dataset.read);
		const items = container.dataset.each ? answer[container.dataset.each] : [answer];
		const rows = container.dataset.read === "groves" ? directoryRows(items) : items;
		for (const item of rows) {
			const copy = template.content.cloneNode(true);
			fill(copy, { item });
			container.append(copy);
		}
		if (items.length === 0) {
			show(container, { marked: "data-empty" });
		}
		container.dataset.state = "read";
	} catch {
		show(container, { marked: "data-failed" });
		container.dataset.state = "failed";
	}
}

function sendOnSubmit(form) {
	form.addEventListener("submit", async (event) => {
		event.preventDefault();
		const outcome = form.querySelector("[data-outcome]");
		const button = form.querySelector("button");
		if (button) {
			button.disabled = true;
		}
		try {
			await sendToRoute(form.dataset.send, { fields: Object.fromEntries(new FormData(form)) });
			form.reset();
			form.dataset.state = "sent";
			if (outcome) {
				outcome.textContent = form.dataset.sent || "Sent.";
			}
		} catch (error) {
			form.dataset.state = "failed";
			if (outcome) {
				outcome.textContent = error.message || "Not sent.";
			}
		} finally {
			if (button) {
				button.disabled = false;
			}
		}
	});
}

// A button marked `data-copy` copies the code that sits beside it, and says so
// on itself for a moment.
function copyOnClick(button) {
	const label = button.textContent;
	button.addEventListener("click", async () => {
		const code = button.parentElement.querySelector("code");
		try {
			await navigator.clipboard.writeText(code.textContent);
			button.textContent = "Copied";
		} catch {
			button.textContent = "Select it";
		}
		setTimeout(() => {
			button.textContent = label;
		}, 1500);
	});
}

document.addEventListener("DOMContentLoaded", () => {
	document.querySelectorAll("[data-read]").forEach(readInto);
	document.querySelectorAll("form[data-send]").forEach(sendOnSubmit);
	document.querySelectorAll("button[data-copy]").forEach(copyOnClick);
});
