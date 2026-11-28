import { SearchBar } from "@web/search/search_bar/search_bar";
import { SearchBarDropdown } from "@web/search/search_bar_dropdown";
import { SearchBarMenu } from "@web/search/search_bar_menu/search_bar_menu";
import { Component, t, useProps, xml } from "@odoo/owl";
import { dropdownProps } from "@web/core/dropdown/dropdown";

class MrpDisplaySearchBarDropdown extends Component {
    static template = xml`
        <SearchBarDropdown t-props="this.props" menuClass="this.mrpDisplayMenuClass" />
    `;

    static components = { SearchBarDropdown };

    props = useProps({
        ...dropdownProps,
        popoverWillCloseOnClickAway: t.function(),
    });

    get mrpDisplayMenuClass() {
        return (this.props.menuClass || "")
            .replace("start-50", "")
            .replace("translate-middle-x", "")
            .trim();
    }
}

export class MrpDisplaySearchBarMenu extends SearchBarMenu {
    static components = {
        ...SearchBarMenu.components,
        SearchBarDropdown: MrpDisplaySearchBarDropdown,
    };
}

export class MrpDisplaySearchBar extends SearchBar {
    static components = {
        ...SearchBar.components,
        SearchBarMenu: MrpDisplaySearchBarMenu,
    };

    removeFacet(facet) {
        if (facet.color === "info") {
            this.env.searchModel.state.workorderFilters.forEach((f) => {
                f.isActive = false;
            });
            return;
        } else if (facet.type === "favorite" && this.env.searchModel.workorders) {
            for (const filter of this.env.searchModel.state.workorderFilters) {
                filter.isActive = false;
            }
        }
        return super.removeFacet(facet);
    }
}
MrpDisplaySearchBar.template = "mrp_workorder.MrpDisplaySearchBar";
