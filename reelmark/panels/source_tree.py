"""Tree of loaded media sources."""

from typing import List

from PySide6 import QtCore, QtGui, QtWidgets

from reelmark.theme import COLOR_ACCENT


class SourceTree(QtWidgets.QTreeWidget):
    """
    The loaded media, organised by the reviewer into folders.

    Sources are the leaves; folders are whatever the reviewer makes. Items can
    be dragged between folders and reordered, folders can be nested, renamed
    and created, and the whole arrangement is saved with the session.

    The rest of the window still addresses sources by their row in
    ``self.sources``. That row is stored on each leaf and never changes when
    things are moved around, so nothing outside this class had to learn about
    folders. ``currentRow`` and ``setCurrentRow`` keep the old list contract.
    """

    currentRowChanged = QtCore.Signal(int)
    structureChanged = QtCore.Signal()

    ROW = QtCore.Qt.ItemDataRole.UserRole  # source row on a leaf, or None
    KIND = QtCore.Qt.ItemDataRole.UserRole + 1  # "folder" or "source"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)
        self.setIndentation(14)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed
            | QtWidgets.QAbstractItemView.EditTrigger.SelectedClicked
        )
        # Internal move: this is the drag-and-drop that reorganises the tree.
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

        self._entries: List[dict] = []  # by row: {"text","tooltip","kind"}
        self._blocked = False
        self.currentItemChanged.connect(self._on_current_item)
        self.itemChanged.connect(self._on_item_changed)

    # -- list compatible surface -----------------------------------------
    def count(self) -> int:
        return len(self._entries)

    def addItem(self, item) -> None:
        """Takes the QListWidgetItem the window builds and appends a leaf."""
        row = len(self._entries)
        self._entries.append(
            {
                "text": item.text(),
                "tooltip": item.toolTip(),
                "kind": item.data(QtCore.Qt.ItemDataRole.UserRole) or "",
            }
        )
        leaf = self._make_leaf(row)
        target = self._current_folder_container()
        target.addChild(leaf)
        target.setExpanded(True)

    def takeItem(self, row: int):
        """Remove a leaf and renumber every leaf after it."""
        leaf = self._leaf_for_row(row)
        if leaf is not None:
            parent = leaf.parent() or self.invisibleRootItem()
            parent.removeChild(leaf)
        if 0 <= row < len(self._entries):
            entry = self._entries.pop(row)
        else:
            entry = None
        self._renumber(from_row=row)
        self.structureChanged.emit()
        return entry

    def clear(self) -> None:
        self._entries = []
        self._blocked = True
        super().clear()
        self._blocked = False

    def currentRow(self) -> int:
        item = self.currentItem()
        if item is None or item.data(0, self.KIND) != "source":
            return -1
        row = item.data(0, self.ROW)
        return -1 if row is None else int(row)

    def setCurrentRow(self, row: int) -> None:
        leaf = self._leaf_for_row(row)
        if leaf is None:
            return
        self._blocked = True
        self.setCurrentItem(leaf)
        self._blocked = False
        self.currentRowChanged.emit(row)

    # -- folders ----------------------------------------------------------
    def _make_leaf(self, row: int) -> QtWidgets.QTreeWidgetItem:
        entry = self._entries[row]
        leaf = QtWidgets.QTreeWidgetItem([entry["text"]])
        leaf.setToolTip(0, entry["tooltip"])
        leaf.setData(0, self.ROW, row)
        leaf.setData(0, self.KIND, "source")
        # Leaves can be dragged, but nothing may be dropped inside them.
        leaf.setFlags(
            (leaf.flags() | QtCore.Qt.ItemFlag.ItemIsDragEnabled) & ~QtCore.Qt.ItemFlag.ItemIsDropEnabled
        )
        return leaf

    def _make_folder(self, name: str) -> QtWidgets.QTreeWidgetItem:
        folder = QtWidgets.QTreeWidgetItem([name])
        folder.setData(0, self.ROW, None)
        folder.setData(0, self.KIND, "folder")
        folder.setFlags(
            folder.flags()
            | QtCore.Qt.ItemFlag.ItemIsEditable
            | QtCore.Qt.ItemFlag.ItemIsDragEnabled
            | QtCore.Qt.ItemFlag.ItemIsDropEnabled
        )
        font = folder.font(0)
        font.setBold(True)
        folder.setFont(0, font)
        folder.setForeground(0, QtGui.QBrush(QtGui.QColor(COLOR_ACCENT)))
        folder.setIcon(0, self._folder_icon())
        return folder

    def _folder_icon(self) -> QtGui.QIcon:
        style = self.style()
        return style.standardIcon(QtWidgets.QStyle.StandardPixmap.SP_DirIcon)

    def _current_folder_container(self) -> QtWidgets.QTreeWidgetItem:
        """Where a newly added source should go: the selected folder, or root."""
        item = self.currentItem()
        while item is not None:
            if item.data(0, self.KIND) == "folder":
                return item
            item = item.parent()
        return self.invisibleRootItem()

    def create_folder(self, name: str = "New Folder", at_root: bool = False) -> None:
        """
        Add a folder.

        By default it nests inside whatever is selected, so folders can be
        built up. at_root forces it to the top level instead, which is how a
        reviewer keeps several independent trees side by side, one per
        sequence or per delivery.
        """
        folder = self._make_folder(name)
        container = self.invisibleRootItem() if at_root else self._current_folder_container()
        container.addChild(folder)
        if container is not self.invisibleRootItem():
            container.setExpanded(True)
        self.setCurrentItem(folder)
        self.editItem(folder, 0)
        self.structureChanged.emit()

    def move_current_to_root(self) -> None:
        """Lift the selected item out of its folder, up to the top level."""
        item = self.currentItem()
        if item is None:
            return
        parent = item.parent()
        if parent is None:
            return  # already at the root
        parent.removeChild(item)
        self.invisibleRootItem().addChild(item)
        self._reparent_leaves_off_leaves()
        self.setCurrentItem(item)
        self.structureChanged.emit()

    def rename_current(self) -> None:
        item = self.currentItem()
        if item is not None and item.data(0, self.KIND) == "folder":
            self.editItem(item, 0)

    def remove_current_folder(self) -> None:
        """Delete a folder, lifting its contents up to where it was."""
        item = self.currentItem()
        if item is None or item.data(0, self.KIND) != "folder":
            return
        parent = item.parent() or self.invisibleRootItem()
        insert_at = parent.indexOfChild(item)
        children = item.takeChildren()
        parent.removeChild(item)
        for offset, child in enumerate(children):
            parent.insertChild(insert_at + offset, child)
        self.structureChanged.emit()

    # -- leaf bookkeeping -------------------------------------------------
    def _iter_items(self, parent=None):
        parent = parent or self.invisibleRootItem()
        for index in range(parent.childCount()):
            child = parent.child(index)
            yield child
            yield from self._iter_items(child)

    def _leaf_for_row(self, row):
        for item in self._iter_items():
            if item.data(0, self.KIND) == "source" and item.data(0, self.ROW) == row:
                return item
        return None

    def _renumber(self, from_row: int = 0) -> None:
        """After a removal, shift every leaf row above the gap down by one."""
        for item in self._iter_items():
            if item.data(0, self.KIND) != "source":
                continue
            value = item.data(0, self.ROW)
            if value is not None and value > from_row:
                item.setData(0, self.ROW, value - 1)

    # -- structure persistence -------------------------------------------
    def structure(self) -> list:
        """The folder layout, as nested dicts, for the session file."""

        def walk(parent):
            out = []
            for index in range(parent.childCount()):
                child = parent.child(index)
                if child.data(0, self.KIND) == "folder":
                    out.append(
                        {
                            "type": "folder",
                            "name": child.text(0),
                            "expanded": child.isExpanded(),
                            "children": walk(child),
                        }
                    )
                else:
                    out.append({"type": "source", "row": child.data(0, self.ROW)})
            return out

        return walk(self.invisibleRootItem())

    def apply_structure(self, layout: list) -> None:
        """Rebuild the tree from a saved layout, ignoring rows that are gone."""
        if not layout:
            return
        valid = set(range(len(self._entries)))
        placed = set()

        self._blocked = True
        super().clear()

        def build(parent, nodes):
            for node in nodes:
                if node.get("type") == "folder":
                    folder = self._make_folder(node.get("name", "Folder"))
                    parent.addChild(folder)
                    build(folder, node.get("children", []))
                    folder.setExpanded(bool(node.get("expanded", True)))
                else:
                    row = node.get("row")
                    if row in valid and row not in placed:
                        parent.addChild(self._make_leaf(row))
                        placed.add(row)

        build(self.invisibleRootItem(), layout)
        # Any source not mentioned in the saved layout lands at the root.
        for row in sorted(valid - placed):
            self.invisibleRootItem().addChild(self._make_leaf(row))
        self._blocked = False

    # -- events -----------------------------------------------------------
    def dropEvent(self, event) -> None:
        # Let Qt perform the internal move, then make sure nothing was dropped
        # onto a leaf (which would nest a source inside a source).
        super().dropEvent(event)
        self._reparent_leaves_off_leaves()
        self.structureChanged.emit()

    def _reparent_leaves_off_leaves(self) -> None:
        moved = True
        while moved:
            moved = False
            for item in list(self._iter_items()):
                parent = item.parent()
                if parent is not None and parent.data(0, self.KIND) == "source":
                    grandparent = parent.parent() or self.invisibleRootItem()
                    parent.removeChild(item)
                    grandparent.addChild(item)
                    moved = True

    def _on_item_changed(self, item, _column) -> None:
        if item.data(0, self.KIND) == "folder":
            self.structureChanged.emit()

    def _on_current_item(self, current, _previous) -> None:
        if self._blocked or current is None:
            return
        if current.data(0, self.KIND) != "source":
            return
        row = current.data(0, self.ROW)
        if row is not None:
            self.currentRowChanged.emit(int(row))

    def _show_menu(self, position) -> None:
        menu = QtWidgets.QMenu(self)
        item = self.itemAt(position)
        if item is not None:
            self.setCurrentItem(item)
        menu.addAction("New folder here", lambda: self.create_folder())
        menu.addAction("New top-level folder", lambda: self.create_folder(at_root=True))
        if item is not None and item.data(0, self.KIND) == "folder":
            menu.addSeparator()
            menu.addAction("Rename folder", self.rename_current)
            menu.addAction("Delete folder (keep contents)", self.remove_current_folder)
        if item is not None and item.parent() is not None:
            menu.addAction("Move to top level", self.move_current_to_root)
        menu.exec(self.viewport().mapToGlobal(position))
