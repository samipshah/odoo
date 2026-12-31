import { registry } from "@web/core/registry";
import { download } from "@web/core/network/download";
import { user } from "@web/core/user";
import { patch } from "@web/core/utils/patch";
import { exprToBoolean } from "@web/core/utils/strings";
import { ListController } from "@web/views/list/list_controller";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { exportAllItem } from "@web/views/list/export_all/export_all";

// The server refuses these without an approval. Here the person gets a request form in place of an error.
const EXPORTS = [
    "/web/export/xlsx",
    "/web/export/csv",
    "/web/pivot/export_xlsx",
    "/product/export/pricelist",
    "/om_report_engine/export",
];
const originalDownload = download._download;

export const exportRequestService = {
    dependencies: ["action", "orm", "dialog"],
    start(env, { action, orm, dialog }) {
        download._download = async (options) => {
            const url = (options.url || "").replace(/\/$/, "");
            const free =
                !EXPORTS.includes(url) ||
                (await user.hasGroup("base.group_allow_export")) ||
                (url === "/om_report_engine/export" &&
                    (await user.hasGroup("dm_access.group_accounting_reports")));
            if (free) {
                return originalDownload(options);
            }
            const data = {};
            for (const [key, value] of Object.entries(options.data)) {
                data[key] = value instanceof Blob ? await value.text() : String(value);
            }
            const request = await orm.call("dm.export.request", "ask", [url, data]);
            dialog.closeAll();
            await action.doAction(request);
        };
    },
};
registry.category("services").add("dm_export_request", exportRequestService);

// The approved file. The server compares it with the approval, so nothing here can change it.
registry.category("actions").add("dm_access_download", async (env, { params }) => {
    const data = { ...params.data };
    if (params.url === "/web/pivot/export_xlsx") {
        data.data = new Blob([data.data], { type: "application/json" });
    }
    await originalDownload({ url: params.url, data });
    return { type: "ir.actions.client", tag: "soft_reload" };
});

patch(ListController.prototype, {
    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems();
        items.export.isAvailable = () => true;
        return items;
    },
});
patch(KanbanController.prototype, {
    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems();
        items.export.isAvailable = () => true;
        return items;
    },
});
exportAllItem.isDisplayed = (env) =>
    ["kanban", "list"].includes(env.config.viewType) &&
    !env.model.root.selection.length &&
    exprToBoolean(env.config.viewArch.getAttribute("export_xlsx"), true);
