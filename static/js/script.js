document.addEventListener("DOMContentLoaded", () => {
    "use strict";

    // ==================================================
    // ELEMENTS
    // ==================================================

    const $ = id => document.getElementById(id);

    const sendBtn = $("send-btn");
    const stopBtn = $("stop-btn");
    const messageInput = $("messageinput");
    const chatBox = $("chatbox");
    const newChatBtn = $("new-chat");
    const copyChatBtn = $("copy-chat-btn");
    const interviewData = $("interview-data");
    const chatTitleEl = $("chat-title");
    const usageGuide = $("usage-guide");
    const searchInput = $("chat-search");
    const pinnedSection = $("pinned-section");
    const pinnedList = $("pinned-chats");
    const recentList = $("recent-chats");
    const archivedSection = $("archived-section");
    const archivedList = $("archived-chats");
    const archivedCount = $("archived-count");
    const menuEl = $("chat-menu");
    const toastEl = $("toast");
    const srStatus = $("sr-status");
    const menuToggle = $("menu-toggle");
    const sidebarOverlay = $("sidebar-overlay");

    const infoCompany = $("info-company");
    const infoRole = $("info-role");
    const infoRound = $("info-round");

    if (!sendBtn || !messageInput || !chatBox) {
        console.error("Chat elements are missing from chat.html.");
        return;
    }

    const SEND_LABEL = sendBtn.textContent.trim() || "Send";
    const THINKING_LABEL = "Thinking...";

    // ==================================================
    // INTERVIEW DETAILS
    // ==================================================

    let company = interviewData?.dataset.company || "TCS";
    let role = interviewData?.dataset.role || "Frontend Developer";
    let round = interviewData?.dataset.round || "Technical Interview \u2013 Round 1";

    function updateInterviewInfo(chat) {
        if (!chat) return;

        company = chat.company || company;
        role = chat.role || role;
        round = chat.interview_round || round;

        if (infoCompany) infoCompany.textContent = company;
        if (infoRole) infoRole.textContent = role;
        if (infoRound) infoRound.textContent = round;

        if (interviewData) {
            interviewData.dataset.company = company;
            interviewData.dataset.role = role;
            interviewData.dataset.round = round;
        }

        setChatTitle(chat.title);
    }

    function setChatTitle(title) {
        if (chatTitleEl) {
            chatTitleEl.textContent = title || "Interview Conversation";
        }
    }

    // ==================================================
    // STATE
    // ==================================================

    let currentChatId = null;
    let currentMessages = [];      // [{ role: "user" | "assistant", content }]

    let chats = [];                // sidebar data
    let searchTerm = "";
    let listRequest = 0;

    let isSending = false;
    let isCreatingChat = false;

    let activeController = null;
    let requestNumber = 0;         // newest send request
    let loadNumber = 0;            // newest "open chat" request
    let stoppedByUser = false;
    let cancelPromise = null;

    let pendingRetry = null;       // retry a saved message without saving twice

    let stickToBottom = true;

    // First words may take a while (Gemini can try several models). The
    // server gives up after 60 s, so 75 s here is only a safety net.
    const FIRST_RESPONSE_TIMEOUT = 75000;
    const IDLE_TIMEOUT = 30000;

    // ==================================================
    // SMALL HELPERS
    // ==================================================

    async function apiRequest(url, options = {}) {
        const response = await fetch(url, options);

        if (!response.ok) {
            let message = `Server error: ${response.status}`;

            try {
                const data = await response.json();
                message = data.error || data.message || message;
            } catch (_) {}

            throw new Error(message);
        }

        return response;
    }

    async function apiJson(url, method, body) {
        const response = await apiRequest(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: body === undefined ? undefined : JSON.stringify(body)
        });

        return response.json();
    }

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (_) {
            const area = document.createElement("textarea");

            area.value = text;
            area.style.position = "fixed";
            area.style.opacity = "0";
            document.body.appendChild(area);
            area.select();

            let ok = false;

            try {
                ok = document.execCommand("copy");
            } catch (_) {}

            area.remove();
            return ok;
        }
    }

    let toastTimer = null;

    function showToast(message, kind = "ok") {
        if (!toastEl) return;

        toastEl.textContent = message;
        toastEl.className = `toast ${kind}`;
        toastEl.hidden = false;

        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => { toastEl.hidden = true; }, 2800);
    }

    function announce(message) {
        if (srStatus) srStatus.textContent = message;
    }

    function seconds(ms) {
        return (ms / 1000).toFixed(1) + "s";
    }

    // ==================================================
    // MARKDOWN
    // ==================================================

    function renderMarkdown(element, content) {
        const text = String(content || "");

        if (window.marked && window.DOMPurify) {
            element.classList.remove("plain");

            element.innerHTML = DOMPurify.sanitize(
                marked.parse(text, { breaks: true })
            );

            element.querySelectorAll("a").forEach(link => {
                link.target = "_blank";
                link.rel = "noopener noreferrer";
            });
        } else {
            element.classList.add("plain");
            element.textContent = text;
        }
    }

    // Adds a Copy button to every code block (done once, after rendering).
    function decorateCode(element) {
        element.querySelectorAll("pre").forEach(pre => {
            if (pre.querySelector(".code-copy-btn")) return;

            const button = document.createElement("button");

            button.type = "button";
            button.className = "code-copy-btn";
            button.textContent = "Copy code";

            button.addEventListener("click", async () => {
                const code = pre.querySelector("code");
                const ok = await copyText((code || pre).innerText);

                button.textContent = ok ? "Copied!" : "Copy failed";
                setTimeout(() => { button.textContent = "Copy code"; }, 1200);
            });

            pre.appendChild(button);
        });
    }

    // Draws streamed text at most about 16 times per second instead of once
    // per chunk, so long answers never block typing, scrolling or Stop.
    function createRenderer(element) {
        let timer = null;
        let latest = "";

        return {
            update(text) {
                latest = text;

                if (timer) return;

                timer = setTimeout(() => {
                    timer = null;
                    renderMarkdown(element, latest);
                    scrollToBottom();
                }, 60);
            },

            flush(text) {
                clearTimeout(timer);
                timer = null;
                renderMarkdown(element, text);
                decorateCode(element);
            },

            stop() {
                clearTimeout(timer);
                timer = null;
            }
        };
    }

    // ==================================================
    // SCROLL
    // ==================================================

    chatBox.addEventListener("scroll", () => {
        stickToBottom =
            chatBox.scrollHeight - chatBox.scrollTop - chatBox.clientHeight < 80;
    }, { passive: true });

    function scrollToBottom(force = false) {
        if (force) stickToBottom = true;

        if (stickToBottom) {
            chatBox.scrollTop = chatBox.scrollHeight;
        }
    }

    // ==================================================
    // MESSAGES
    // ==================================================

    function typingIndicator() {
        const span = document.createElement("span");

        span.className = "typing";
        span.setAttribute("role", "img");
        span.setAttribute("aria-label", "The interviewer is typing");
        span.innerHTML = "<i></i><i></i><i></i>";

        return span;
    }

    function displayMessage(content, sender, options = {}) {
        const messageDiv = document.createElement("div");
        const isUser = sender === "user";

        messageDiv.className = `message ${isUser ? "user-message" : "bot-message"}`;

        if (options.thinking) messageDiv.classList.add("thinking-message");
        if (options.interrupted) messageDiv.classList.add("interrupted-message");

        if (options.error) {
            messageDiv.classList.add("error-message");
            messageDiv.setAttribute("role", "alert");
        }

        if (!options.error) {
            const label = document.createElement("div");

            label.className = "message-label";
            label.textContent = isUser ? "You" : "AI Interviewer";
            messageDiv.appendChild(label);
        }

        const contentDiv = document.createElement("div");

        contentDiv.className = "message-content";

        if (options.thinking) {
            contentDiv.appendChild(typingIndicator());
        } else if (isUser || options.error) {
            contentDiv.textContent = String(content || "");
        } else {
            renderMarkdown(contentDiv, content);
            decorateCode(contentDiv);
        }

        messageDiv.appendChild(contentDiv);

        const message = { element: messageDiv, contentElement: contentDiv };

        if (!isUser && !options.thinking && !options.error) {
            addFooter(message, content, options);
        }

        (options.parent || chatBox).appendChild(messageDiv);

        if (!options.parent) scrollToBottom();

        return message;
    }

    // Footer under an AI message: Copy button, timing, interruption note.
    function addFooter(message, content, options = {}) {
        message.element.querySelector(".message-footer")?.remove();

        const footer = document.createElement("div");

        footer.className = "message-footer";

        const copyButton = document.createElement("button");

        copyButton.type = "button";
        copyButton.className = "message-copy-btn";
        copyButton.textContent = "Copy";

        copyButton.addEventListener("click", async () => {
            const ok = await copyText(String(content || ""));

            copyButton.textContent = ok ? "Copied!" : "Copy failed";
            setTimeout(() => { copyButton.textContent = "Copy"; }, 1200);
        });

        footer.appendChild(copyButton);

        if (options.interrupted) {
            const note = document.createElement("span");

            note.className = "interrupted-note";
            note.textContent = options.note || "Response was interrupted. This is the part that was received.";
            footer.appendChild(note);
        }

        if (options.stats) {
            const stats = document.createElement("span");

            stats.textContent = options.stats;
            footer.appendChild(stats);
        }

        message.element.appendChild(footer);
    }

    function renderMessages(messages) {
        chatBox.innerHTML = "";

        const list = Array.isArray(messages) ? messages : [];
        const fragment = document.createDocumentFragment();

        currentMessages = [];

        list.forEach(message => {
            const content = message.content ?? message.message ?? "";

            if (!String(content).trim()) return;

            const senderRole = message.role || message.sender || "assistant";
            const sender = senderRole === "user" ? "user" : "bot";

            currentMessages.push({
                role: sender === "user" ? "user" : "assistant",
                content
            });

            displayMessage(content, sender, {
                parent: fragment,
                interrupted: message.status === "interrupted"
            });
        });

        chatBox.appendChild(fragment);

        // The guide is only needed before the first answer.
        if (usageGuide) {
            usageGuide.open = !currentMessages.some(m => m.role === "user");
        }

        scrollToBottom(true);
    }

    // ==================================================
    // SENDING STATE (the ONLY place that changes the buttons)
    // ==================================================

    function autoGrow() {
        messageInput.style.height = "auto";
        messageInput.style.height = Math.min(messageInput.scrollHeight, 160) + "px";
    }

    function setSendingState(value) {
        isSending = value;

        sendBtn.disabled = value;
        sendBtn.textContent = value ? THINKING_LABEL : SEND_LABEL;
        sendBtn.setAttribute("aria-busy", String(value));

        if (stopBtn) stopBtn.hidden = !value;

        chatBox.setAttribute("aria-busy", String(value));

        messageInput.disabled = value;
    }

    // ==================================================
    // URL
    // ==================================================

    function setChatUrl(chatId) {
        try {
            const url = new URL(window.location.href);

            url.pathname = "/chat";
            url.search = "";
            url.searchParams.set("chat_id", chatId);

            window.history.replaceState({}, "", url);
        } catch (_) {}
    }

    // ==================================================
    // CANCEL
    // ==================================================

    // Tells the server to stop writing an answer. Best effort.
    function notifyCancel(chatId) {
        if (!chatId) return Promise.resolve();

        return fetch(`/api/chats/${encodeURIComponent(chatId)}/cancel`, {
            method: "POST",
            keepalive: true
        }).catch(() => {});
    }

    function cancelActiveRequest() {
        requestNumber++;

        if (activeController) {
            notifyCancel(currentChatId);
            activeController.abort();
            activeController = null;
        }

        pendingRetry = null;

        chatBox
            .querySelectorAll(".thinking-message")
            .forEach(element => element.remove());

        setSendingState(false);
    }

    // ==================================================
    // SIDEBAR
    // ==================================================

    function sortChats() {
        chats.sort((a, b) =>
            (Number(b.pinned) - Number(a.pinned)) ||
            String(b.updated_at).localeCompare(String(a.updated_at)) ||
            (b.id - a.id)
        );
    }

    async function loadChats() {
        const mine = ++listRequest;

        try {
            const url = searchTerm
                ? `/api/chats?q=${encodeURIComponent(searchTerm)}`
                : "/api/chats";

            const result = await (await apiRequest(url)).json();

            // A newer search was started while this one was loading.
            if (mine !== listRequest) return;

            chats = Array.isArray(result) ? result : result.chats || [];

            renderSidebar();

        } catch (error) {
            console.error("Loading recent chats failed:", error);
        }
    }

    function fillList(container, items, emptyText) {
        container.innerHTML = "";

        if (!items.length) {
            if (emptyText) {
                const empty = document.createElement("p");

                empty.className = "empty-state";
                empty.textContent = emptyText;
                container.appendChild(empty);
            }

            return;
        }

        const fragment = document.createDocumentFragment();

        items.forEach(chat => fragment.appendChild(createChatItem(chat)));

        container.appendChild(fragment);
    }

    function renderSidebar() {
        const pinned = chats.filter(c => c.pinned && !c.archived);
        const recent = chats.filter(c => !c.pinned && !c.archived);
        const archived = chats.filter(c => c.archived);

        pinnedSection.hidden = pinned.length === 0;

        fillList(pinnedList, pinned, "");

        fillList(
            recentList,
            recent,
            searchTerm
                ? `No conversations match \u201C${searchTerm}\u201D.`
                : "No conversations yet. Start a new interview."
        );

        fillList(
            archivedList,
            archived,
            searchTerm ? "No archived matches." : "Nothing archived."
        );

        archivedCount.textContent = archived.length ? `(${archived.length})` : "";

        if (searchTerm && archived.length) archivedSection.open = true;
    }

    function createChatItem(chat) {
        const item = document.createElement("div");

        item.className = "recent-chat-item";
        item.dataset.chatId = chat.id;

        if (String(chat.id) === String(currentChatId)) {
            item.classList.add("active");
        }

        const title = chat.title || "New Interview";

        const titleButton = document.createElement("button");

        titleButton.type = "button";
        titleButton.className = "recent-chat-title";
        titleButton.title = title;

        if (String(chat.id) === String(currentChatId)) {
            titleButton.setAttribute("aria-current", "true");
        }

        const label = document.createElement("span");

        label.className = "label";
        label.textContent = title;
        titleButton.appendChild(label);

        if (chat.pinned) titleButton.appendChild(badge("Pinned"));
        if (chat.shared) titleButton.appendChild(badge("Shared"));

        titleButton.addEventListener("click", () => openChat(chat.id));

        const menuButton = document.createElement("button");

        menuButton.type = "button";
        menuButton.className = "chat-menu-btn";
        menuButton.textContent = "\u22EE";
        menuButton.setAttribute("aria-label", `Options for ${title}`);
        menuButton.setAttribute("aria-haspopup", "menu");
        menuButton.setAttribute("aria-expanded", "false");

        menuButton.addEventListener("click", event => {
            event.stopPropagation();

            if (menuEl.hidden || menuTrigger !== menuButton) {
                openMenu(chat, menuButton);
            } else {
                closeMenu(true);
            }
        });

        item.appendChild(titleButton);
        item.appendChild(menuButton);

        return item;
    }

    function badge(text) {
        const span = document.createElement("span");

        span.className = "badge";
        span.textContent = text;

        return span;
    }

    function applyChatUpdate(updated) {
        const index = chats.findIndex(c => c.id === updated.id);

        if (index >= 0) {
            chats[index] = { ...chats[index], ...updated };
        }

        if (String(updated.id) === String(currentChatId)) {
            setChatTitle(updated.title);
        }

        sortChats();
        renderSidebar();
    }

    // ==================================================
    // THREE-DOT MENU
    // ==================================================

    let menuChat = null;
    let menuTrigger = null;

    function openMenu(chat, trigger) {
        closeMenu(false);

        menuChat = chat;
        menuTrigger = trigger;

        $("menu-pin").textContent = chat.pinned ? "Unpin" : "Pin";
        $("menu-pin").hidden = chat.archived;
        $("menu-archive").textContent = chat.archived ? "Restore" : "Archive";

        menuEl.hidden = false;

        const rect = trigger.getBoundingClientRect();
        const width = menuEl.offsetWidth;
        const height = menuEl.offsetHeight;

        let left = Math.min(rect.left, window.innerWidth - width - 8);
        let top = rect.bottom + 4;

        if (top + height > window.innerHeight - 8) {
            top = Math.max(8, rect.top - height - 4);
        }

        menuEl.style.left = Math.max(8, left) + "px";
        menuEl.style.top = top + "px";

        trigger.setAttribute("aria-expanded", "true");

        menuEl.querySelector("button:not([hidden])").focus();
    }

    function closeMenu(returnFocus) {
        if (menuEl.hidden) return;

        menuEl.hidden = true;

        if (menuTrigger) {
            menuTrigger.setAttribute("aria-expanded", "false");
            if (returnFocus) menuTrigger.focus();
        }
    }

    menuEl.addEventListener("click", event => {
        const button = event.target.closest("button[data-action]");

        if (!button || !menuChat) return;

        const chat = menuChat;
        const action = button.dataset.action;

        closeMenu(false);

        if (action === "share") startShare(chat);
        if (action === "rename") startRename(chat);
        if (action === "delete") startDelete(chat);
        if (action === "pin") changeChat(chat, { pinned: !chat.pinned },
            chat.pinned ? "Conversation unpinned" : "Conversation pinned");
        if (action === "archive") changeChat(chat, { archived: !chat.archived },
            chat.archived ? "Conversation restored" : "Conversation archived");
    });

    menuEl.addEventListener("keydown", event => {
        const items = Array.from(menuEl.querySelectorAll("button:not([hidden])"));
        const index = items.indexOf(document.activeElement);

        if (event.key === "ArrowDown") {
            event.preventDefault();
            items[(index + 1) % items.length].focus();
        } else if (event.key === "ArrowUp") {
            event.preventDefault();
            items[(index - 1 + items.length) % items.length].focus();
        } else if (event.key === "Home") {
            event.preventDefault();
            items[0].focus();
        } else if (event.key === "End") {
            event.preventDefault();
            items[items.length - 1].focus();
        } else if (event.key === "Tab") {
            closeMenu(false);
        }
    });

    document.addEventListener("click", event => {
        if (!menuEl.hidden && !menuEl.contains(event.target)) closeMenu(false);
    });

    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && !menuEl.hidden) closeMenu(true);
    });

    window.addEventListener("resize", () => closeMenu(false));

    // Pin / unpin / archive / restore.
    async function changeChat(chat, changes, successMessage) {
        try {
            const result = await apiJson(
                `/api/chats/${encodeURIComponent(chat.id)}`, "PATCH", changes
            );

            applyChatUpdate(result.chat);
            showToast(successMessage);

        } catch (error) {
            showToast(error.message, "error");
        }
    }

    // ==================================================
    // DIALOGS
    // ==================================================

    function openDialog(dialog) {
        if (typeof dialog.showModal === "function") {
            dialog.showModal();
        } else {
            dialog.setAttribute("open", "");
        }
    }

    function closeDialog(dialog) {
        if (typeof dialog.close === "function") {
            dialog.close();
        } else {
            dialog.removeAttribute("open");
        }
    }

    document.querySelectorAll("dialog [data-close]").forEach(button => {
        button.addEventListener("click", () => closeDialog(button.closest("dialog")));
    });

    function showDialogError(element, message) {
        element.textContent = message;
        element.hidden = !message;
    }

    // ---- rename ----

    const renameDialog = $("rename-dialog");
    const renameForm = $("rename-form");
    const renameInput = $("rename-input");
    const renameError = $("rename-error");
    const renameSave = $("rename-save");

    let renameTarget = null;

    function startRename(chat) {
        renameTarget = chat;
        renameInput.value = chat.title || "";
        showDialogError(renameError, "");
        openDialog(renameDialog);
        renameInput.focus();
        renameInput.select();
    }

    renameForm.addEventListener("submit", async event => {
        event.preventDefault();

        const title = renameInput.value.trim();

        if (!title) {
            showDialogError(renameError, "Enter a title for this conversation.");
            return;
        }

        renameSave.disabled = true;

        try {
            const result = await apiJson(
                `/api/chats/${encodeURIComponent(renameTarget.id)}`,
                "PATCH",
                { title }
            );

            applyChatUpdate(result.chat);
            closeDialog(renameDialog);
            showToast("Conversation renamed");

        } catch (error) {
            showDialogError(renameError, error.message);

        } finally {
            renameSave.disabled = false;
        }
    });

    // ---- share ----

    const shareDialog = $("share-dialog");
    const shareOff = $("share-off");
    const shareOn = $("share-on");
    const shareConfirm = $("share-confirm");
    const shareCreate = $("share-create");
    const shareUrl = $("share-url");
    const shareCopy = $("share-copy");
    const shareRevoke = $("share-revoke");
    const shareError = $("share-error");

    let shareTarget = null;

    function showShareState(state) {
        shareOff.hidden = Boolean(state.shared);
        shareOn.hidden = !state.shared;
        shareUrl.value = state.share_url || "";
        shareConfirm.checked = false;
        shareCreate.disabled = true;
    }

    async function startShare(chat) {
        shareTarget = chat;

        showDialogError(shareError, "");
        showShareState({ shared: false });
        openDialog(shareDialog);

        try {
            const state = await (await apiRequest(
                `/api/chats/${encodeURIComponent(chat.id)}/share`
            )).json();

            showShareState(state);

        } catch (error) {
            showDialogError(shareError, error.message);
        }
    }

    shareConfirm.addEventListener("change", () => {
        shareCreate.disabled = !shareConfirm.checked;
    });

    shareCreate.addEventListener("click", async () => {
        shareCreate.disabled = true;

        try {
            const state = await apiJson(
                `/api/chats/${encodeURIComponent(shareTarget.id)}/share`,
                "POST",
                { confirm: true }
            );

            showShareState(state);
            applyChatUpdate({ id: shareTarget.id, shared: true });
            showToast("Link created");

        } catch (error) {
            showDialogError(shareError, error.message);
            shareCreate.disabled = !shareConfirm.checked;
        }
    });

    shareCopy.addEventListener("click", async () => {
        const ok = await copyText(shareUrl.value);

        shareCopy.textContent = ok ? "Copied!" : "Copy failed";
        setTimeout(() => { shareCopy.textContent = "Copy"; }, 1200);
    });

    shareRevoke.addEventListener("click", async () => {
        shareRevoke.disabled = true;

        try {
            const state = await apiJson(
                `/api/chats/${encodeURIComponent(shareTarget.id)}/share`,
                "DELETE"
            );

            showShareState(state);
            applyChatUpdate({ id: shareTarget.id, shared: false });
            showToast("Sharing stopped. The old link no longer works.");

        } catch (error) {
            showDialogError(shareError, error.message);

        } finally {
            shareRevoke.disabled = false;
        }
    });

    // ---- delete ----

    const deleteDialog = $("delete-dialog");
    const deleteText = $("delete-text");
    const deleteError = $("delete-error");
    const deleteConfirm = $("delete-confirm");

    let deleteTarget = null;

    function startDelete(chat) {
        deleteTarget = chat;
        deleteText.textContent = `\u201C${chat.title || "New Interview"}\u201D`;
        showDialogError(deleteError, "");
        openDialog(deleteDialog);
    }

    deleteConfirm.addEventListener("click", async () => {
        const chat = deleteTarget;

        deleteConfirm.disabled = true;

        try {
            const isCurrent = String(chat.id) === String(currentChatId);

            if (isCurrent) cancelActiveRequest();

            await apiRequest(
                `/api/chats/${encodeURIComponent(chat.id)}`,
                { method: "DELETE" }
            );

            // The sidebar updates immediately.
            chats = chats.filter(c => c.id !== chat.id);
            closeDialog(deleteDialog);
            showToast("Conversation deleted");

            if (isCurrent) {
                currentChatId = null;
                currentMessages = [];
                chatBox.innerHTML = "";
                await createNewChat();
            } else {
                renderSidebar();
            }

        } catch (error) {
            showDialogError(deleteError, error.message);

        } finally {
            deleteConfirm.disabled = false;
        }
    });

    // ==================================================
    // OPEN / CREATE CHAT
    // ==================================================

    async function openChat(chatId) {
        cancelActiveRequest();
        closeSidebar();

        const thisLoad = ++loadNumber;

        currentChatId = chatId;
        currentMessages = [];

        chatBox.innerHTML = "";
        messageInput.value = "";
        autoGrow();

        renderSidebar();

        try {
            const response = await apiRequest(
                `/api/chats/${encodeURIComponent(chatId)}`
            );

            const result = await response.json();

            if (thisLoad !== loadNumber) return;

            updateInterviewInfo(result.chat);
            renderMessages(Array.isArray(result) ? result : result.messages || []);
            setChatUrl(chatId);

            if (!chats.some(c => String(c.id) === String(chatId))) {
                await loadChats();
            }

        } catch (error) {
            if (thisLoad !== loadNumber) return;

            console.error("Opening chat failed:", error);

            displayMessage(
                "Unable to open this conversation. Please refresh and try again.",
                "bot",
                { error: true }
            );
        }
    }

    async function requestNewChat() {
        const result = await apiJson("/api/chats", "POST", {
            company, role, round
        });

        const chatId = result.chat?.id ?? result.chat_id ?? result.id;

        if (!chatId) {
            throw new Error("Chat ID was not returned by Flask.");
        }

        loadNumber++;

        currentChatId = chatId;

        updateInterviewInfo(result.chat);
        renderMessages(result.messages || []);
        setChatUrl(chatId);

        messageInput.value = "";
        autoGrow();
    }

    async function createNewChat() {
        if (isCreatingChat) return;

        isCreatingChat = true;

        cancelActiveRequest();
        closeSidebar();

        try {
            await requestNewChat();

            // New chats appear at the top of the list.
            if (searchInput && searchInput.value) {
                searchInput.value = "";
                searchTerm = "";
            }

            await loadChats();

        } catch (error) {
            console.error("Creating chat failed:", error);

            displayMessage(
                "Unable to create a new interview. Please try again.",
                "bot",
                { error: true }
            );

        } finally {
            isCreatingChat = false;
        }
    }

    // ==================================================
    // SSE PARSER
    // ==================================================

    function parseSSEEvent(rawEvent) {
        let eventType = "";
        const dataLines = [];

        rawEvent.split(/\r?\n/).forEach(line => {
            if (line.startsWith("event:")) {
                eventType = line.slice(6).trim();
            }

            if (line.startsWith("data:")) {
                dataLines.push(line.slice(5).trim());
            }
        });

        if (!dataLines.length) return null;

        const rawData = dataLines.join("\n");

        try {
            const parsed = JSON.parse(rawData);

            if (parsed && typeof parsed === "object") {
                if (!parsed.type && eventType) parsed.type = eventType;
                return parsed;
            }

            return { type: eventType || "chunk", text: String(parsed) };

        } catch (_) {
            return { type: eventType || "chunk", text: rawData };
        }
    }

    function handleStreamEvent(eventData, assistant, state, renderer, timing) {
        if (!eventData) return;

        const type = String(eventData.type || eventData.event || "").toLowerCase();

        if (type === "error" || eventData.error) {
            state.error =
                eventData.error ||
                eventData.message ||
                "Gemini could not generate a response.";

            return;
        }

        if (type === "done" || type === "complete" || eventData.done === true) {
            state.completed = true;
            state.server = {
                ttft: eventData.ttft_ms,
                total: eventData.total_ms,
                model: eventData.model
            };

            return;
        }

        if (type === "start") {
            if (eventData.user_message_id) {
                state.userMessageId = eventData.user_message_id;
            }

            return;
        }

        const text =
            eventData.text ??
            eventData.token ??
            eventData.content ??
            eventData.chunk ??
            "";

        if (text) {
            if (timing.firstToken === null) {
                timing.firstToken = performance.now();
                assistant.element.classList.remove("thinking-message");
            }

            state.text += String(text);
            renderer.update(state.text);
        }
    }

    // ==================================================
    // SEND MESSAGE
    // ==================================================
    // Every path out of this function ends in `finally`, which always puts
    // the buttons and the input back to normal.

    async function sendMessage() {
        const userMessage = messageInput.value.trim();

        if (!userMessage || isSending) return;

        // Lock IMMEDIATELY (before any await): no double submissions.
        setSendingState(true);
        announce("Generating the interviewer's reply");

        const thisRequest = ++requestNumber;

        const controller = new AbortController();

        activeController = controller;
        stoppedByUser = false;
        cancelPromise = null;

        let timedOut = false;
        let timeoutId = null;

        function armTimeout(milliseconds) {
            clearTimeout(timeoutId);

            timeoutId = setTimeout(() => {
                timedOut = true;
                controller.abort();
            }, milliseconds);
        }

        const timing = { start: performance.now(), firstToken: null };

        const state = {
            text: "",
            error: null,
            completed: false,
            userMessageId: null,
            server: null
        };

        const retry =
            pendingRetry && pendingRetry.message === userMessage
                ? pendingRetry
                : null;

        pendingRetry = null;

        if (retry) state.userMessageId = retry.messageId;

        let userBubble = null;
        let assistant = null;
        let renderer = null;

        try {
            if (!currentChatId) {
                await requestNewChat();

                if (thisRequest !== requestNumber) return;
            }

            const chatId = currentChatId;

            messageInput.value = "";
            autoGrow();

            if (!retry) {
                currentMessages.push({ role: "user", content: userMessage });

                userBubble = displayMessage(userMessage, "user");

                if (usageGuide) usageGuide.open = false;
            }

            assistant = displayMessage("", "bot", { thinking: true });
            renderer = createRenderer(assistant.contentElement);

            scrollToBottom(true);
            armTimeout(FIRST_RESPONSE_TIMEOUT);

            const payload = { message: userMessage };

            if (retry) {
                payload.retry = true;
                payload.message_id = retry.messageId;
            }

            const response = await apiRequest(
                `/api/chats/${encodeURIComponent(chatId)}/messages/stream`,
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "Accept": "text/event-stream"
                    },
                    body: JSON.stringify(payload),
                    signal: controller.signal
                }
            );

            if (!response.body) {
                throw new Error("No response stream received.");
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();

            let buffer = "";

            while (true) {
                const { value, done } = await reader.read();

                // The user opened another chat: stop quietly.
                if (thisRequest !== requestNumber) {
                    reader.cancel().catch(() => {});
                    return;
                }

                if (done) break;

                buffer += decoder.decode(value, { stream: true });

                const events = buffer.split(/\r?\n\r?\n/);

                buffer = events.pop() || "";

                const lengthBefore = state.text.length;

                for (const rawEvent of events) {
                    handleStreamEvent(
                        parseSSEEvent(rawEvent), assistant, state, renderer, timing
                    );

                    if (state.error || state.completed) break;
                }

                // Words are arriving: a shorter silence is allowed now.
                if (state.text.length > lengthBefore) armTimeout(IDLE_TIMEOUT);

                // Stop reading as soon as the server says "done" or "error".
                if (state.error || state.completed) {
                    reader.cancel().catch(() => {});
                    break;
                }
            }

            if (!state.error && !state.completed && buffer.trim()) {
                handleStreamEvent(
                    parseSSEEvent(buffer), assistant, state, renderer, timing
                );
            }

            if (state.error) throw new Error(state.error);

            if (!state.text.trim()) {
                throw new Error("The AI returned an empty response. Please try again.");
            }

            if (!state.completed) {
                throw new Error("The AI response was interrupted. Please try again.");
            }

            // ---- success ----
            const end = performance.now();

            const firstWord = timing.firstToken === null
                ? null
                : timing.firstToken - timing.start;

            console.info("Reply timing", {
                browser_first_word_ms: firstWord === null ? null : Math.round(firstWord),
                browser_total_ms: Math.round(end - timing.start),
                server_first_word_ms: state.server?.ttft,
                server_total_ms: state.server?.total,
                model: state.server?.model
            });

            currentMessages.push({ role: "assistant", content: state.text });

            assistant.element.classList.remove("thinking-message");
            renderer.flush(state.text);

            addFooter(assistant, state.text, {
                stats: firstWord === null
                    ? ""
                    : `First words ${seconds(firstWord)} \u00B7 total ${seconds(end - timing.start)}`
            });

            announce("The interviewer's reply is ready");
            scrollToBottom();

        } catch (error) {
            // A newer request or a chat switch took over.
            if (thisRequest !== requestNumber) return;

            if (renderer) renderer.stop();

            const hasPartial = Boolean(state.text.trim());
            const userStopped = stoppedByUser && error.name === "AbortError";

            if (!userStopped) console.error("Sending message failed:", error);

            // Keep any text that was already received.
            if (assistant) {
                if (hasPartial) {
                    assistant.element.classList.remove("thinking-message");
                    assistant.element.classList.add("interrupted-message");

                    renderMarkdown(assistant.contentElement, state.text);
                    decorateCode(assistant.contentElement);

                    addFooter(assistant, state.text, {
                        interrupted: true,
                        note: userStopped
                            ? "Stopped. This is the part that was received."
                            : "Interrupted. This is the part that was received."
                    });

                    currentMessages.push({ role: "assistant", content: state.text });

                } else {
                    assistant.element.remove();
                }
            }

            if (state.userMessageId) {
                // The server saved the answer: a retry will not duplicate it.
                pendingRetry = { message: userMessage, messageId: state.userMessageId };

            } else if (userBubble) {
                // The server never confirmed the answer: take it back.
                userBubble.element.remove();
                currentMessages.pop();
            }

            if (userStopped) {
                announce("Generation stopped");

                // Nothing was received: give the answer back for editing.
                if (!hasPartial) messageInput.value = userMessage;

                showToast("Stopped");

            } else {
                let message;

                if (timedOut) {
                    message = "The AI response timed out. Please try again.";
                } else if (error.name === "AbortError") {
                    message = "The request was cancelled. Please try again.";
                } else if (error instanceof TypeError) {
                    message = "Could not reach the server. Make sure Flask is running, then try again.";
                } else {
                    message = error.message || "Something went wrong. Please try again.";
                }

                displayMessage(message, "bot", { error: true });
                announce(message);

                // Put the answer back so the candidate can press Send again.
                messageInput.value = userMessage;
            }

            autoGrow();

        } finally {
            clearTimeout(timeoutId);

            // The server must hear "cancel" before the next message is sent.
            if (cancelPromise) await cancelPromise;

            // An old request must not unlock a newer request.
            if (thisRequest === requestNumber) {
                activeController = null;
                cancelPromise = null;

                setSendingState(false);

                messageInput.focus();

                loadChats();
            }
        }
    }

    // ==================================================
    // STOP GENERATING
    // ==================================================

    if (stopBtn) {
        stopBtn.addEventListener("click", () => {
            if (!isSending || !activeController) return;

            stoppedByUser = true;
            cancelPromise = notifyCancel(currentChatId);
            activeController.abort();
        });
    }

    // ==================================================
    // COPY ENTIRE CHAT
    // ==================================================

    if (copyChatBtn) {
        copyChatBtn.addEventListener("click", async () => {
            const conversation = currentMessages
                .map(m => `${m.role === "user" ? "You" : "Interviewer"}: ${m.content}`)
                .join("\n\n");

            const ok = await copyText(conversation);

            copyChatBtn.textContent = ok ? "Copied!" : "Copy failed";

            setTimeout(() => { copyChatBtn.textContent = "Copy Chat"; }, 1500);
        });
    }

    // ==================================================
    // MOBILE SIDEBAR
    // ==================================================

    function closeSidebar() {
        document.body.classList.remove("sidebar-open");

        if (menuToggle) menuToggle.setAttribute("aria-expanded", "false");
    }

    if (menuToggle) {
        menuToggle.addEventListener("click", () => {
            const open = document.body.classList.toggle("sidebar-open");

            menuToggle.setAttribute("aria-expanded", String(open));
        });
    }

    if (sidebarOverlay) sidebarOverlay.addEventListener("click", closeSidebar);

    // ==================================================
    // EVENT LISTENERS
    // ==================================================

    sendBtn.addEventListener("click", sendMessage);

    messageInput.addEventListener("input", autoGrow);

    messageInput.addEventListener("keydown", event => {
        if (
            event.key === "Enter" &&
            !event.shiftKey &&
            !event.isComposing
        ) {
            event.preventDefault();
            sendMessage();
        }
    });

    if (newChatBtn) newChatBtn.addEventListener("click", createNewChat);

    let searchTimer = null;

    if (searchInput) {
        searchInput.addEventListener("input", () => {
            clearTimeout(searchTimer);

            searchTimer = setTimeout(() => {
                searchTerm = searchInput.value.trim();
                loadChats();
            }, 250);
        });
    }

    // ==================================================
    // INITIALIZE
    // ==================================================

    async function initializeChat() {
        const params = new URLSearchParams(window.location.search);
        const chatId = params.get("chat_id");

        if (chatId) {
            await loadChats();
            await openChat(chatId);
        } else {
            await createNewChat();
        }
    }

    initializeChat();
});