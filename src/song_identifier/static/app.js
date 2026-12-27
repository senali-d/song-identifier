const form = document.querySelector("#form");
const input = document.querySelector("#url");
const heard = document.querySelector("#heard");
const button = document.querySelector("#submit");
const lyricsButton = document.querySelector("#lyrics");
const result = document.querySelector("#result");

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const request = { url: input.value.trim() || null, heard: heard.value.trim() };
  run(button, request.url ? loadingView() : searchingView("Searching for your words"), () =>
    post("/api/identify", request, resultView),
  );
});

lyricsButton.addEventListener("click", () => {
  const url = input.value.trim();
  if (!url) {
    showResult(errorView("Paste a video link to get its lyrics."));
    return;
  }
  run(lyricsButton, searchingView("Looking for the lyrics"), () => post("/api/lyrics", { url }, lyricsView));
});

async function run(pressed, waitingView, work) {
  if (button.disabled) return;
  const hadFocus = document.activeElement === pressed;
  button.disabled = lyricsButton.disabled = true;
  document.body.dataset.state = "listening";
  showResult(waitingView);
  showResult(await work());
  button.disabled = lyricsButton.disabled = false;
  document.body.dataset.state = "done";
  // Disabling a focused button drops the focus, which strands keyboard users.
  if (hadFocus && document.activeElement === document.body) pressed.focus();
}

function showResult(view) {
  result.replaceChildren(view);
  result.scrollIntoView({ block: "nearest" });
}

async function post(path, request, view) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
  } catch {
    return errorView("The server could not be reached. Check that the app is running.");
  }
  try {
    const body = await response.json();
    return response.ok ? view(body) : errorView(body.error.message);
  } catch {
    return errorView("Something went wrong on the server. Try again in a moment.");
  }
}

function searchingView(message) {
  return element("p", { className: "strong" }, message);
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
            lyricsOpener({ url: link }),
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
  view.append(lyricsOpener({ title: song.title, artist: song.artist ?? "" }));
  if (song.link && isWebLink(song.link)) {
    view.append(element("a", { href: song.link, target: "_blank", rel: "noopener noreferrer" }, "Open song page"));
  }
  return view;
}

/** A button that adds the lyrics under its song. After an error it stays, to try again. */
function lyricsOpener(request) {
  const opener = element("button", { type: "button", className: "small" }, "Show lyrics");
  opener.addEventListener("click", async () => {
    opener.disabled = true;
    opener.textContent = "Looking for the lyrics";
    const song = opener.closest("li, .song");
    song.querySelector(".error")?.remove();
    const view = await post("/api/lyrics", request, lyricsView);
    song.append(view);
    if (view.classList.contains("error")) {
      opener.disabled = false;
      opener.textContent = "Show lyrics";
    } else {
      opener.remove();
    }
  });
  return opener;
}

const LYRICS_SOURCES = {
  lrclib: "Lyrics from LRCLIB",
  captions: "From the video's captions",
  automatic_captions: "Automatic captions, may be wrong",
};

function lyricsView({ title, artist, source, lines, english_letters: letters, meaning }) {
  const name = artist && !title.includes(artist) ? `${title} - ${artist}` : title;
  const view = element("section", { className: "lyrics" }, element("h3", {}, name));
  if (!source) {
    const search = `https://www.google.com/search?q=${encodeURIComponent(`${title} lyrics`)}`;
    view.append(element("p", {}, "No lyrics found for this song."), outsideLink(search, "Search Google for the lyrics"));
    return view;
  }
  view.append(element("p", { className: "muted" }, LYRICS_SOURCES[source]));
  if (lines.length) view.append(lineList(lines, letters));
  if (meaning) {
    view.append(element("h4", {}, "Meaning in English, from the video's captions"), lineList(meaning));
  } else if (letters) {
    // Repeated lines are left out because the address has a length limit.
    const text = [...new Set(lines)].join("\n").slice(0, 1200);
    const translate = `https://translate.google.com/?sl=auto&tl=en&op=translate&text=${encodeURIComponent(text)}`;
    view.append(outsideLink(translate, "See the meaning in Google Translate"));
  }
  return view;
}

/** English letters lead when there are some, with the original line under each. */
function lineList(lines, letters) {
  return element(
    "ol",
    {},
    ...lines.map((line, i) =>
      letters?.[i]
        ? element("li", {}, letters[i], element("span", { className: "muted" }, line))
        : element("li", {}, line),
    ),
  );
}

function outsideLink(href, text) {
  return element("a", { href, target: "_blank", rel: "noopener noreferrer" }, text);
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
