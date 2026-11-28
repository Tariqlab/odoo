/**
 * Text of the user instructions of a salary rule (an HTML field), for tooltips and
 * dropdowns: the text of its blocks, one per line by default.
 *
 * @param {string} html
 * @param {Object} [options]
 * @param {string} [options.separator="\n"] between the blocks of the instructions
 * @returns {string}
 */
export function userInstructionsText(html, { separator = "\n" } = {}) {
    if (!html) {
        return "";
    }
    const body = new DOMParser().parseFromString(html, "text/html").body;
    const blocks = [...body.querySelectorAll("p, div, h1, h2, h3, h4, h5, h6, blockquote, li")]
        .map((el) => el.textContent.trim())
        .filter(Boolean);
    return blocks.length ? blocks.join(separator) : (body.textContent || "").trim();
}
