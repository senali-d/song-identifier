const form = document.querySelector("#form");
const input = document.querySelector("#url");
const heard = document.querySelector("#heard");
const button = document.querySelector("#submit");
const result = document.querySelector("#result");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (button.disabled) return;

  const buttonHadFocus = document.activeElement === button;
  button.disabled = true;
  document.body.dataset.state = "listening";
  showResult(input.value.trim() ? loadingView() : searchingView());
  showResult(await identify(input.value.trim(), heard.value.trim()));
  button.disabled = false;
  document.body.dataset.state = "done";
  // Disabling a focused button drops the focus, which strands keyboard users.
  if (buttonHadFocus && document.activeElement === document.body) button.focus();
});

function showResult(view) {
  result.replaceChildren(view);
  result.scrollIntoView({ block: "nearest" });
}

async function identify(url, heard) {
  let response;
  try {
    response = await fetch("/api/identify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url || null, heard }),
    });
  } catch {
    return errorView("The server could not be reached. Check that the app is running.");
  }
  try {
    const body = await response.json();
    return response.ok ? resultView(body) : errorView(body.error.message);
  } catch {
    return errorView("Something went wrong on the server. Try again in a moment.");
  }
}

function searchingView() {
  return element("p", { className: "strong" }, "Searching for your words");
}

function loadingView() {
  const bars = element("div", { className: "bars" }, ...Array.from({ length: 4 }, () => element("span")));
  bars.setAttribute("aria-hidden", "true");
  return element(
    "div",
    { className: "loading" },
    bars,
    element(
      "div",
      {},
      element("p", { className: "strong" }, "Listening to the video"),
      element("p", { className: "muted" }, "This takes several seconds, and longer for long videos."),
    ),
  );
}

function errorView(message) {
  return element("p", { className: "error" }, message);
}

const SOURCES = {
  heard: "Found from the words you heard",
  caption: "Found from the video's caption",
  video_search: "Videos that may match the words you heard",
};

/** A confirmed match leads. Otherwise a suggestion from words is better evidence than the sound. */
function resultView({ song, confirmed, suggestions, video_title: videoTitle }) {
  const views = [];
  if (song) views.push(songView(song, confirmed, videoTitle));
  if (suggestions.length) {
    const view = suggestionsView(suggestions);
    if (confirmed) views.push(view);
    else views.unshift(view);
  }
  return element("div", { className: "results" }, ...views);
}

function suggestionsView(suggestions) {
  return element(
    "section",
    {},
    element("p", { className: "caveat muted" }, `${SOURCES[suggestions[0].source]}. Listen to check.`),
    element(
      "ul",
      { className: "suggestions" },
      ...suggestions.map(({ title, artist, link, source }) =>
        element(
          "li",
          {},
          cover(link),
          element(
            "div",
            {},
            isWebLink(link)
              ? element("a", { href: link, target: "_blank", rel: "noopener noreferrer" }, title)
              : element("span", {}, title),
            ...(artist ? [element("p", { className: "muted" }, credit(artist, source))] : []),
          ),
        ),
      ),
    ),
  );
}

/** YouTube serves a picture for every video id. The title next to it carries the meaning. */
function cover(link) {
  const id = URL.parse(link)?.searchParams.get("v") ?? "";
  const image = element("img", { alt: "", src: `https://i.ytimg.com/vi/${encodeURIComponent(id)}/mqdefault.jpg` });
  image.addEventListener("error", () => image.classList.add("missing"));
  return image;
}

/** A song search finds one of possibly many recordings, so its artist may not be the one heard. */
function credit(artist, source) {
  return source === "video_search" ? artist : `Version by ${artist}. Other artists may have recorded it too.`;
}

function songView(song, confirmed, videoTitle) {
  const details = [
    ["Album", song.album],
    ["Released", song.release_date && formatDate(song.release_date)],
    ["Video", videoTitle],
  ].filter(([, value]) => value);

  const view = element(
    "article",
    { className: "song" },
    ...(confirmed ? [] : [element("p", { className: "caveat muted" }, "Possible match from the sound. It may be a different song.")]),
    element("h2", {}, song.title),
    song.artist
      ? element("p", { className: "artist" }, song.artist)
      : element("p", { className: "artist muted" }, "Artist not identified"),
    element("dl", {}, ...details.flatMap(([term, value]) => [element("dt", {}, term), element("dd", {}, value)])),
  );
  if (song.link && isWebLink(song.link)) {
    view.append(element("a", { href: song.link, target: "_blank", rel: "noopener noreferrer" }, "Open song page"));
  }
  return view;
}

function isWebLink(link) {
  return ["http:", "https:"].includes(URL.parse(link)?.protocol);
}

/** AudD can send a partial date, such as only a year. Show that as it is. */
function formatDate(date) {
  const parsed = /^\d{4}-\d{2}-\d{2}$/.test(date) ? new Date(`${date}T00:00`) : new Date(NaN);
  return Number.isNaN(parsed.getTime()) ? date : parsed.toLocaleDateString("en", { dateStyle: "long" });
}

/** Strings passed as children become text nodes, so remote text is never parsed as HTML. */
function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}
