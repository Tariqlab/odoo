const MESSAGE_START = "<TALLYMESSAGE";
const MESSAGE_END = "</TALLYMESSAGE>";

/**
 * Tally exports XML in UTF-16 ("Unicode") or in UTF-8/ASCII.
 *
 * @param {Blob} file
 * @returns {Promise<string>}
 */
async function getEncoding(file) {
    const [first, second] = new Uint8Array(await file.slice(0, 2).arrayBuffer());
    // With a byte order mark, else from the null byte of the first character, `<` in UTF-16
    if ((first === 0xfe && second === 0xff) || first === 0x00) {
        return "utf-16be";
    }
    if ((first === 0xff && second === 0xfe) || second === 0x00) {
        return "utf-16le";
    }
    return "utf-8";
}

/**
 * Read a Tally XML export as a stream and yield its TALLYMESSAGE elements, as strings.
 * Each message contains one or several Tally objects (group, ledger, voucher...).
 * The file is never fully loaded in memory, so it can be bigger than what the browser can hold.
 *
 * @param {Blob} file
 * @param {(bytes: number) => Promise|undefined} [onRead] called with the number of bytes of each
 *     block read, the reading waits for the promise it returns
 */
async function* readTallyMessages(file, onRead) {
    const encoding = await getEncoding(file);
    const countBytes = new TransformStream({
        async transform(block, controller) {
            await onRead?.(block.byteLength);
            controller.enqueue(block);
        },
    });
    const reader = file
        .stream()
        .pipeThrough(countBytes)
        .pipeThrough(new TextDecoderStream(encoding))
        .getReader();
    let buffer = "";
    let done = false;
    try {
        while (!done) {
            const result = await reader.read();
            done = result.done;
            buffer += result.value || "";
            let start = buffer.indexOf(MESSAGE_START);
            while (start !== -1) {
                const end = buffer.indexOf(MESSAGE_END, start);
                if (end === -1) {
                    break;
                }
                yield buffer.slice(start, end + MESSAGE_END.length);
                buffer = buffer.slice(end + MESSAGE_END.length);
                start = buffer.indexOf(MESSAGE_START);
            }
            if (start === -1) {
                // Only keep what could be the beginning of the next message
                buffer = buffer.slice(-MESSAGE_START.length);
            }
        }
    } finally {
        // Stops reading the file when the import stops before its end
        await reader.cancel();
    }
}

// The Odoo transpiler doesn't handle `export` on generator functions
export { readTallyMessages };

/**
 * The vouchers are imported after all the masters (groups, ledgers, voucher types...) they refer to.
 *
 * @param {string} message
 */
export function isVoucherMessage(message) {
    return /^<TALLYMESSAGE[^>]*>\s*<VOUCHER[\s>]/.test(message);
}
