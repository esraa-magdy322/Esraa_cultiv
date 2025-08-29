/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, useState } from "@odoo/owl";

export class OwlDevTodoList extends Component {
    setup() {
        this.state = useState({ value: 1 });
    }
}

OwlDevTodoList.template = "owl_dev.TodoList";

registry.category("actions").add("owl_dev.action_to_do_list_js", OwlDevTodoList);
