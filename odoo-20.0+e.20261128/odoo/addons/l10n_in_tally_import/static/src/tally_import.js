import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { delay } from "@web/core/utils/concurrency";
import { DEFAULT_MAX_FILE_SIZE } from "@web/core/utils/files";
import { useService } from "@web/core/utils/hooks";
import { useSubEnv } from "@web/owl2/utils";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { session } from "@web/session";
import { Component, proxy, t, useProps } from "@odoo/owl";
import { useImportModel } from "@base_import/import_model";
import { ImportDataProgress } from "@base_import/import_data_progress/import_data_progress";
import { isVoucherMessage, readTallyMessages } from "@l10n_in_tally_import/tally_reader";

// Number of Tally messages (one object each) imported, or of journal entries posted, by request. The messages are
// also limited in size, see getChunks.
const IMPORT_CHUNK_SIZE = 200;
const POST_CHUNK_SIZE = 500;

class TallyImportWizardFormController extends FormController {
    setup() {
        super.setup();
        useSubEnv({ tallyFileState: { files: [] } });
    }
}

class TallyImportUploader extends Component {
    static template = "l10n_in_tally_import.TallyImportUploader";

    props = useProps(standardWidgetProps);

    setup() {
        this.fileState = proxy(this.env.tallyFileState);
    }

    onFilesChange(ev) {
        this.fileState.files = [...ev.target.files];
    }
}

class TallyReadProgress extends Component {
    static template = "l10n_in_tally_import.TallyReadProgress";

    props = useProps({ readProgress: t.object() });
}

class TallyImportButton extends Component {
    static template = "l10n_in_tally_import.TallyImportButton";

    props = useProps(standardWidgetProps);

    setup() {
        this.fileState = proxy(this.env.tallyFileState);
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.importModel = useImportModel({ env: this.env });
        this.importState = proxy({
            started: false,
            totalChunks: 0,
            readProgress: { value: 0 },
            importProgress: { value: 0, step: 1 },
            interrupted: false,
        });
    }

    /**
     * Yield the messages of the files by chunks, either the masters or the vouchers.
     *
     * @param {boolean} vouchers
     * @param {(bytes: number) => Promise|undefined} [onRead] called with the number of bytes of each block read, the
     *     reading waits for the promise it returns
     */
    async *getChunks(vouchers, onRead) {
        const encoder = new TextEncoder();
        let chunk = [];
        let chunkBytes = 0;
        const maxUploadSize = session.max_file_upload_size || DEFAULT_MAX_FILE_SIZE;
        for (const file of this.fileState.files) {
            for await (const message of readTallyMessages(file, onRead)) {
                if (isVoucherMessage(message) !== vouchers) {
                    continue;
                }
                // The size of the message in the JSON of the request
                const messageBytes = encoder.encode(JSON.stringify(message)).length + 1;
                const isFull =
                    chunk.length === IMPORT_CHUNK_SIZE ||
                    chunkBytes + messageBytes > maxUploadSize;
                if (chunk.length && isFull) {
                    yield chunk;
                    chunk = [];
                    chunkBytes = 0;
                }
                chunk.push(message);
                chunkBytes += messageBytes;
            }
        }
        if (chunk.length) {
            yield chunk;
        }
    }

    async countChunks() {
        // The files are read twice: for the masters, then for the vouchers
        const totalBytes = 2 * this.fileState.files.reduce((total, file) => total + file.size, 0);
        let bytesRead = 0;
        const onRead = (bytes) => {
            bytesRead += bytes;
            const value = Math.floor((bytesRead / totalBytes) * 100);
            if (value !== this.importState.readProgress.value) {
                this.importState.readProgress.value = value;
                // The files are read faster than they are processed: let the browser render, except
                // in a hidden tab, where the timers are slowed down
                if (!document.hidden) {
                    return delay();
                }
            }
        };
        let chunks = 0;
        let vouchers = 0;
        for (const isVoucher of [false, true]) {
            for await (const messages of this.getChunks(isVoucher, onRead)) {
                chunks++;
                if (isVoucher) {
                    vouchers += messages.length;
                }
            }
        }
        // Nothing to post without any Tally object, e.g. in another kind of file
        return chunks && chunks + Math.ceil((vouchers + 1) / POST_CHUNK_SIZE);
    }

    async call(method, kwargs) {
        const result = await this.orm.call("l10n_in.tally.import.wizard", method, [[this.props.record.resId]], kwargs);
        // The step is the chunk being imported, the value the percentage of chunks imported
        const { importProgress: progress, totalChunks } = this.importState;
        progress.value = Math.min(100, Math.round((progress.step / totalChunks) * 100));
        progress.step = Math.min(progress.step + 1, totalChunks);
        return result;
    }

    async startImportProcess() {
        // The button can be clicked again until the import blocks the UI
        if (this.importState.started) {
            return;
        }
        this.importState.started = true;
        try {
            if (await this.props.record.save()) {
                await this.importFiles();
            }
        } finally {
            this.importState.started = false;
        }
    }

    async importFiles() {
        this.importModel.block(_t("Reading the Tally files..."), {
            class: TallyReadProgress,
            props: { readProgress: this.importState.readProgress },
        });
        let importError = null;
        try {
            this.importState.totalChunks = await this.countChunks();
            // Blocking again without unblocking would keep showing the reading progress
            this.importModel.unblock();
            if (!this.importState.totalChunks) {
                this.notification.add(_t("The files don't contain any data of Tally. Select the XML exports of Tally."), {
                    type: "danger",
                });
                return;
            }
            this.importModel.block(_t("Importing from Tally"), {
                class: ImportDataProgress,
                props: {
                    stopImport: () => (this.importState.interrupted = true),
                    totalSteps: this.importState.totalChunks,
                    importProgress: this.importState.importProgress,
                },
            });
            // All the masters are imported before the vouchers that use them
            for (const vouchers of [false, true]) {
                for await (const messages of this.getChunks(vouchers)) {
                    await this.call("process_chunk", { messages });
                    if (this.importState.interrupted) {
                        return;
                    }
                }
            }
            // The bills are reconciled when all their entries are posted
            let remaining;
            do {
                remaining = await this.call("post_chunk", { limit: POST_CHUNK_SIZE });
            } while (remaining && !this.importState.interrupted);
            if (!remaining) {
                await this.call("finish_import", {});
            }
        } catch (error) {
            importError = error;
        } finally {
            this.importModel.unblock();
            if (this.importState.totalChunks) {
                // What was imported, also after an error or an interruption
                try {
                    const action = await this.orm.call("l10n_in.tally.import.wizard", "import_summary_action", [[this.props.record.resId]]);
                    await this.action.doAction(action);
                } catch (error) {
                    importError ??= error;
                }
            }
        }
        if (importError) {
            throw importError;
        }
    }
}

registry.category("views").add("tally_import_wizard_form", {
    ...formView,
    Controller: TallyImportWizardFormController,
});
registry.category("view_widgets").add("tally_import_uploader", { component: TallyImportUploader });
registry.category("view_widgets").add("tally_import_button", { component: TallyImportButton });
