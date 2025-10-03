"""
restaurant_pos.py

Single-file Restaurant POS system using Tkinter + SQLite.

Features:
- Menu stored in SQLite
- Table management
- Order entry
- Kitchen screen showing pending orders
- Billing / Cashier bill preview
- Simple printing to default printer on Windows (text file). Optional PDF via reportlab.

Run:
    python restaurant_pos.py
"""

import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import os
import tempfile
from datetime import datetime
import threading

# Optional import for PDF generation
try:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as pdf_canvas
    REPORTLAB_AVAILABLE = True
except Exception:
    REPORTLAB_AVAILABLE = False

DB_FILE = "restaurant_pos.db"

# --------------------------
# Database utilities
# --------------------------
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # Tables
    c.execute('''
        CREATE TABLE IF NOT EXISTS menu_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL,
            category TEXT
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS tables (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            table_id INTEGER,
            status TEXT, -- placed, preparing, ready, served, paid
            total REAL,
            created_at TEXT,
            updated_at TEXT,
            FOREIGN KEY(table_id) REFERENCES tables(id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            menu_item_id INTEGER,
            qty INTEGER,
            price REAL,
            FOREIGN KEY(order_id) REFERENCES orders(id),
            FOREIGN KEY(menu_item_id) REFERENCES menu_items(id)
        )
    ''')
    conn.commit()

    # Seed default tables if not exist (e.g., 10 tables)
    c.execute("SELECT COUNT(*) FROM tables")
    count_tables = c.fetchone()[0]
    if count_tables == 0:
        for i in range(1, 11):
            c.execute("INSERT INTO tables (name) VALUES (?)", (f"Table {i}",))
        conn.commit()

    # Seed sample menu items if table empty
    c.execute("SELECT COUNT(*) FROM menu_items")
    count_menu = c.fetchone()[0]
    if count_menu == 0:
        sample_items = [
            ("Margherita Pizza", 250.0, "Pizza"),
            ("Veg Burger", 120.0, "Burger"),
            ("Chicken Burger", 150.0, "Burger"),
            ("French Fries", 80.0, "Sides"),
            ("Caesar Salad", 140.0, "Salad"),
            ("Grilled Chicken", 280.0, "Main"),
            ("Spaghetti Alfredo", 220.0, "Pasta"),
            ("Coke (330ml)", 40.0, "Beverage"),
            ("Orange Juice", 70.0, "Beverage"),
            ("Chocolate Brownie", 90.0, "Dessert"),
        ]
        c.executemany("INSERT INTO menu_items (name, price, category) VALUES (?, ?, ?)", sample_items)
        conn.commit()

    conn.close()

def get_connection():
    return sqlite3.connect(DB_FILE)

# --------------------------
# Data access helpers
# --------------------------
def fetch_tables():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name FROM tables ORDER BY id")
    rows = c.fetchall()
    conn.close()
    return rows

def fetch_menu_items():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, price, category FROM menu_items ORDER BY category, name")
    rows = c.fetchall()
    conn.close()
    return rows

def create_order(table_id, items):
    """
    items: list of dicts {menu_item_id, qty, price}
    """
    conn = get_connection()
    c = conn.cursor()
    now = datetime.now().isoformat()
    total = sum(i['qty'] * i['price'] for i in items)
    c.execute("INSERT INTO orders (table_id, status, total, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
              (table_id, 'placed', total, now, now))
    order_id = c.lastrowid
    for it in items:
        c.execute("INSERT INTO order_items (order_id, menu_item_id, qty, price) VALUES (?, ?, ?, ?)",
                  (order_id, it['menu_item_id'], it['qty'], it['price']))
    conn.commit()
    conn.close()
    return order_id

def add_items_to_order(order_id, items):
    conn = get_connection()
    c = conn.cursor()
    for it in items:
        c.execute("INSERT INTO order_items (order_id, menu_item_id, qty, price) VALUES (?, ?, ?, ?)",
                  (order_id, it['menu_item_id'], it['qty'], it['price']))
    # update total and timestamp
    c.execute("SELECT SUM(qty * price) FROM order_items WHERE order_id = ?", (order_id,))
    total = c.fetchone()[0] or 0.0
    now = datetime.now().isoformat()
    c.execute("UPDATE orders SET total = ?, updated_at = ? WHERE id = ?", (total, now, order_id))
    conn.commit()
    conn.close()

def fetch_orders_for_table(table_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, status, total, created_at, updated_at FROM orders WHERE table_id = ? ORDER BY id DESC", (table_id,))
    rows = c.fetchall()
    conn.close()
    return rows

def fetch_order_items(order_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute('''
        SELECT mi.name, oi.qty, oi.price
        FROM order_items oi
        JOIN menu_items mi ON oi.menu_item_id = mi.id
        WHERE oi.order_id = ?
    ''', (order_id,))
    rows = c.fetchall()
    conn.close()
    return rows

def fetch_pending_orders_for_kitchen():
    conn = get_connection()
    c = conn.cursor()
    c.execute('''
        SELECT o.id, t.name, o.status, o.total, o.created_at
        FROM orders o
        LEFT JOIN tables t ON o.table_id = t.id
        WHERE o.status IN ('placed', 'preparing')
        ORDER BY o.created_at
    ''')
    rows = c.fetchall()
    conn.close()
    return rows

def update_order_status(order_id, status):
    conn = get_connection()
    c = conn.cursor()
    now = datetime.now().isoformat()
    c.execute("UPDATE orders SET status = ?, updated_at = ? WHERE id = ?", (status, now, order_id))
    conn.commit()
    conn.close()

# --------------------------
# Receipt / Printing Helpers
# --------------------------
def make_text_receipt(order_id):
    # returns path to text file
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT o.id, t.name, o.status, o.total, o.created_at FROM orders o LEFT JOIN tables t ON o.table_id = t.id WHERE o.id = ?", (order_id,))
    order = c.fetchone()
    if not order:
        conn.close()
        raise ValueError("Order not found")
    oid, table_name, status, total, created_at = order
    c.execute('''
        SELECT mi.name, oi.qty, oi.price FROM order_items oi
        JOIN menu_items mi ON oi.menu_item_id = mi.id
        WHERE oi.order_id = ?
    ''', (order_id,))
    items = c.fetchall()
    conn.close()

    lines = []
    lines.append("RESTAURANT POS RECEIPT")
    lines.append("=======================")
    lines.append(f"Order ID : {oid}")
    lines.append(f"Table    : {table_name}")
    lines.append(f"Status   : {status}")
    lines.append(f"Created  : {created_at}")
    lines.append("")
    lines.append("Item                       Qty    Price    Total")
    lines.append("------------------------------------------------")
    for name, qty, price in items:
        total_line = qty * price
        lines.append(f"{name[:24]:24s}  {qty:>3d}   {price:7.2f}  {total_line:7.2f}")
    lines.append("------------------------------------------------")
    lines.append(f"{'TOTAL':>40s}  {total:7.2f}")
    lines.append("")
    lines.append("Thank you for dining with us!")
    text = "\n".join(lines)

    fd, path = tempfile.mkstemp(suffix=".txt", prefix=f"receipt_{order_id}_")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path

def print_receipt_textfile(path):
    """
    Try to send the text file to default printer (Windows uses os.startfile with 'print').
    On other OS, we just open the file location or open the file with default app.
    """
    try:
        if os.name == 'nt':
            # Windows
            os.startfile(path, "print")
        else:
            # For unix/mac: attempt to open with default app (user can then print)
            if os.uname().sysname == "Darwin":
                os.system(f"open '{path}'")
            else:
                os.system(f"xdg-open '{path}' &")
    except Exception as e:
        messagebox.showerror("Print Error", f"Could not send to printer: {e}")

def make_pdf_receipt(order_id, out_path=None):
    if not REPORTLAB_AVAILABLE:
        raise RuntimeError("reportlab not available. Install via `pip install reportlab` to enable PDF receipts.")
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT o.id, t.name, o.status, o.total, o.created_at FROM orders o LEFT JOIN tables t ON o.table_id = t.id WHERE o.id = ?", (order_id,))
    order = c.fetchone()
    if not order:
        conn.close()
        raise ValueError("Order not found")
    oid, table_name, status, total, created_at = order
    c.execute('''
        SELECT mi.name, oi.qty, oi.price FROM order_items oi
        JOIN menu_items mi ON oi.menu_item_id = mi.id
        WHERE oi.order_id = ?
    ''', (order_id,))
    items = c.fetchall()
    conn.close()

    if out_path is None:
        out_path = os.path.join(tempfile.gettempdir(), f"receipt_{order_id}.pdf")

    c = pdf_canvas.Canvas(out_path, pagesize=A4)
    width, height = A4
    y = height - 30
    c.setFont("Helvetica-Bold", 14)
    c.drawString(30, y, "RESTAURANT POS RECEIPT")
    y -= 20
    c.setFont("Helvetica", 10)
    c.drawString(30, y, f"Order ID : {oid}")
    c.drawString(250, y, f"Table : {table_name}")
    y -= 15
    c.drawString(30, y, f"Status : {status}")
    c.drawString(250, y, f"Created : {created_at}")
    y -= 25
    c.drawString(30, y, "Item")
    c.drawString(250, y, "Qty")
    c.drawString(300, y, "Price")
    c.drawString(360, y, "Total")
    y -= 10
    c.line(30, y, width - 30, y)
    y -= 15
    for name, qty, price in items:
        if y < 60:
            c.showPage()
            y = height - 40
        c.drawString(30, y, name[:40])
        c.drawString(250, y, str(qty))
        c.drawString(300, y, f"{price:.2f}")
        c.drawString(360, y, f"{qty*price:.2f}")
        y -= 15
    y -= 10
    c.line(30, y, width - 30, y)
    y -= 20
    c.drawString(300, y, "TOTAL:")
    c.drawString(360, y, f"{total:.2f}")
    y -= 40
    c.drawString(30, y, "Thank you for dining with us!")
    c.save()
    return out_path

# --------------------------
# GUI Application
# --------------------------
class POSApp:
    def __init__(self, root):
        self.root = root
        root.title("Restaurant POS System")
        root.geometry("1100x700")
        # main frames
        self.left_frame = ttk.Frame(root, padding=8)
        self.left_frame.pack(side=tk.LEFT, fill=tk.Y)

        self.center_frame = ttk.Frame(root, padding=8)
        self.center_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.right_frame = ttk.Frame(root, padding=8)
        self.right_frame.pack(side=tk.RIGHT, fill=tk.Y)

        # data caches
        self.tables = fetch_tables()
        self.menu_items = fetch_menu_items()

        # current selections
        self.selected_table_id = None
        self.current_cart = []  # list of dicts {menu_item_id, name, price, qty}

        self.create_left_panel()
        self.create_center_panel()
        self.create_right_panel()
        self.kitchen_window = None

        # Poll kitchen/orders every few seconds to update UI (non-blocking)
        self.keep_polling = True
        self.poll_thread = threading.Thread(target=self.poll_updates, daemon=True)
        self.poll_thread.start()

    def create_left_panel(self):
        # Table management
        lbl = ttk.Label(self.left_frame, text="Tables", font=("TkDefaultFont", 12, "bold"))
        lbl.pack(anchor=tk.W, pady=(0,6))

        self.tables_listbox = tk.Listbox(self.left_frame, width=20, height=20)
        self.tables_listbox.pack()
        for tid, tname in self.tables:
            self.tables_listbox.insert(tk.END, f"{tname} (ID:{tid})")
        self.tables_listbox.bind("<<ListboxSelect>>", self.on_table_select)

        # Quick actions
        ttk.Button(self.left_frame, text="Open Kitchen Screen", command=self.open_kitchen_screen).pack(pady=(10,4), fill=tk.X)
        ttk.Button(self.left_frame, text="Refresh Menu", command=self.reload_menu).pack(pady=4, fill=tk.X)
        ttk.Button(self.left_frame, text="Add/Edit Menu Item", command=self.add_edit_menu_item).pack(pady=4, fill=tk.X)

    def create_center_panel(self):
        # Menu list and cart
        top = ttk.Frame(self.center_frame)
        top.pack(fill=tk.BOTH, expand=True)

        menu_frame = ttk.LabelFrame(top, text="Menu")
        menu_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0,10))

        # menu treeview
        self.menu_tree = ttk.Treeview(menu_frame, columns=("name","price"), show='headings', selectmode="browse", height=20)
        self.menu_tree.heading("name", text="Item Name")
        self.menu_tree.heading("price", text="Price")
        self.menu_tree.column("name", width=150, anchor=tk.W)
        self.menu_tree.column("price", width=80, anchor=tk.E)
        self.menu_tree.pack(fill=tk.BOTH, expand=True)
        self.populate_menu_tree()
        self.menu_tree.bind("<Double-1>", self.menu_add_item)

        menu_controls = ttk.Frame(menu_frame)
        menu_controls.pack(fill=tk.X, pady=(6,0))
        ttk.Label(menu_controls, text="Qty:").pack(side=tk.LEFT)
        self.qty_spin = tk.Spinbox(menu_controls, from_=1, to=50, width=5)
        self.qty_spin.pack(side=tk.LEFT, padx=(4,10))
        ttk.Button(menu_controls, text="Add to Cart", command=self.add_selected_menu_to_cart).pack(side=tk.LEFT)

        right_frame = ttk.LabelFrame(top, text="Cart / Order")
        right_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.cart_tree = ttk.Treeview(right_frame, columns=("qty","price","total"), show='headings', height=12)
        self.cart_tree.heading("qty", text="Qty")
        self.cart_tree.heading("price", text="Price")
        self.cart_tree.heading("total", text="Total")
        self.cart_tree.column("qty", width=60, anchor=tk.CENTER)
        self.cart_tree.column("price", width=80, anchor=tk.E)
        self.cart_tree.column("total", width=80, anchor=tk.E)
        self.cart_tree.pack(fill=tk.BOTH, expand=True)

        cart_controls = ttk.Frame(right_frame)
        cart_controls.pack(fill=tk.X, pady=(6,0))
        ttk.Button(cart_controls, text="Remove Selected", command=self.remove_selected_from_cart).pack(side=tk.LEFT)
        ttk.Button(cart_controls, text="Clear Cart", command=self.clear_cart).pack(side=tk.LEFT, padx=(6,0))
        ttk.Label(cart_controls, text="Discount %:").pack(side=tk.LEFT, padx=(10,0))
        self.discount_var = tk.DoubleVar(value=0.0)
        ttk.Entry(cart_controls, textvariable=self.discount_var, width=6).pack(side=tk.LEFT)
        ttk.Button(cart_controls, text="Apply & Place Order", command=self.place_order).pack(side=tk.RIGHT)

        # Below: order history for selected table
        bottom = ttk.LabelFrame(self.center_frame, text="Table Orders / Billing")
        bottom.pack(fill=tk.BOTH, expand=False, pady=(8,0))
        self.table_orders_tree = ttk.Treeview(bottom, columns=("status","total","created"), show='headings', height=6)
        self.table_orders_tree.heading("status", text="Status")
        self.table_orders_tree.heading("total", text="Total")
        self.table_orders_tree.heading("created", text="Created At")
        self.table_orders_tree.pack(fill=tk.BOTH, expand=True)
        self.table_orders_tree.bind("<Double-1>", self.on_table_order_double_click)
        ttk.Button(bottom, text="Mark Selected Order as Paid", command=self.mark_selected_order_paid).pack(pady=6)

    def create_right_panel(self):
        lbl = ttk.Label(self.right_frame, text="Quick Menu Actions", font=("TkDefaultFont", 12, "bold"))
        lbl.pack(anchor=tk.W, pady=(0,6))
        ttk.Button(self.right_frame, text="New Table (Add)", command=self.add_new_table).pack(fill=tk.X, pady=4)
        ttk.Button(self.right_frame, text="Close Selected Table (clear unpaid?)", command=self.close_selected_table).pack(fill=tk.X, pady=4)
        ttk.Separator(self.right_frame).pack(fill=tk.X, pady=8)
        ttk.Label(self.right_frame, text="Kitchen Controls", font=("TkDefaultFont", 10, "bold")).pack(anchor=tk.W)
        ttk.Button(self.right_frame, text="Refresh Kitchen View", command=self.refresh_kitchen).pack(fill=tk.X, pady=4)
        ttk.Button(self.right_frame, text="Auto Mark Old Orders Preparing", command=self.auto_mark_preparing).pack(fill=tk.X, pady=4)

    # ----------------------
    # UI actions
    # ----------------------
    def reload_menu(self):
        self.menu_items = fetch_menu_items()
        self.populate_menu_tree()
        messagebox.showinfo("Menu", "Menu reloaded from DB.")

    def populate_menu_tree(self):
        for row in self.menu_tree.get_children():
            self.menu_tree.delete(row)
        for mid, name, price, category in self.menu_items:
            display = f"{name}"
            self.menu_tree.insert("", tk.END, iid=str(mid), values=(name, f"{price:.2f}"))

    def on_table_select(self, event):
        sel = self.tables_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        table_entry = self.tables[idx]
        self.selected_table_id = table_entry[0]
        self.load_table_orders()
        self.clear_cart()
        self.root.title(f"Restaurant POS System - Selected {table_entry[1]}")

    def menu_add_item(self, event):
        # double click -> add selected item with default qty 1
        self.add_selected_menu_to_cart()

    def add_selected_menu_to_cart(self):
        sel = self.menu_tree.focus()
        if not sel:
            messagebox.showwarning("Select Item", "Please select a menu item to add.")
            return
        mid = int(sel)
        qty = int(self.qty_spin.get())
        # find item
        item = next((m for m in self.menu_items if m[0] == mid), None)
        if not item:
            messagebox.showerror("Error", "Menu item not found.")
            return
        _, name, price, _ = item
        # see if in cart
        existing = next((c for c in self.current_cart if c['menu_item_id'] == mid), None)
        if existing:
            existing['qty'] += qty
        else:
            self.current_cart.append({'menu_item_id': mid, 'name': name, 'price': price, 'qty': qty})
        self.refresh_cart_tree()

    def refresh_cart_tree(self):
        for r in self.cart_tree.get_children():
            self.cart_tree.delete(r)
        for idx, it in enumerate(self.current_cart):
            total = it['qty'] * it['price']
            self.cart_tree.insert("", tk.END, iid=str(idx), values=(it['qty'], f"{it['price']:.2f}", f"{total:.2f}"), text=it['name'])
        # show names as first column by attaching headings via tags is clumsy; show tooltip in selection
        # Instead show name on selection
        self.cart_tree.bind("<<TreeviewSelect>>", self.show_cart_item_name)

    def show_cart_item_name(self, event):
        sel = self.cart_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        it = self.current_cart[idx]
        self.cart_tree.item(sel[0], text=it['name'])

    def remove_selected_from_cart(self):
        sel = self.cart_tree.selection()
        if not sel:
            messagebox.showwarning("Select", "Select an item in cart to remove.")
            return
        idx = int(sel[0])
        del self.current_cart[idx]
        self.refresh_cart_tree()

    def clear_cart(self):
        self.current_cart = []
        self.refresh_cart_tree()

    def place_order(self):
        if not self.selected_table_id:
            messagebox.showwarning("Table", "Select a table first.")
            return
        if not self.current_cart:
            messagebox.showwarning("Cart empty", "Add items to cart first.")
            return
        # optionally apply discount
        discount_pct = float(self.discount_var.get() or 0.0)
        # create raw items list for DB
        items_for_db = []
        for it in self.current_cart:
            price = it['price']
            qty = int(it['qty'])
            items_for_db.append({'menu_item_id': it['menu_item_id'], 'qty': qty, 'price': price})
        order_id = create_order(self.selected_table_id, items_for_db)
        if discount_pct > 0:
            # adjust total in DB (very simple)
            conn = get_connection()
            c = conn.cursor()
            c.execute("SELECT total FROM orders WHERE id = ?", (order_id,))
            total = c.fetchone()[0] or 0.0
            new_total = total * (1.0 - discount_pct / 100.0)
            c.execute("UPDATE orders SET total = ? WHERE id = ?", (new_total, order_id))
            conn.commit()
            conn.close()
        messagebox.showinfo("Order Placed", f"Order {order_id} placed for selected table.")
        # clear cart and refresh orders
        self.clear_cart()
        self.load_table_orders()
        # notify kitchen (change status to preparing)
        update_order_status(order_id, 'preparing')
        self.refresh_kitchen()

    def load_table_orders(self):
        for r in self.table_orders_tree.get_children():
            self.table_orders_tree.delete(r)
        if not self.selected_table_id:
            return
        orders = fetch_orders_for_table(self.selected_table_id)
        for oid, status, total, created_at, updated_at in orders:
            created_fmt = created_at.split("T")[0] + " " + created_at.split("T")[1].split(".")[0]
            self.table_orders_tree.insert("", tk.END, iid=str(oid), values=(status, f"{total:.2f}", created_fmt))
        # store for access
        # nothing else

    def on_table_order_double_click(self, event):
        sel = self.table_orders_tree.selection()
        if not sel:
            return
        oid = int(sel[0])
        self.open_order_detail_window(oid)

    def open_order_detail_window(self, order_id):
        items = fetch_order_items(order_id)
        conn = get_connection()
        c = conn.cursor()
        c.execute("SELECT id, table_id, status, total, created_at FROM orders WHERE id = ?", (order_id,))
        o = c.fetchone()
        conn.close()
        if not o:
            messagebox.showerror("Not found", "Order not found.")
            return
        w = tk.Toplevel(self.root)
        w.title(f"Order {order_id} Detail")
        # items
        tree = ttk.Treeview(w, columns=("qty","price","total"), show='headings')
        tree.heading("qty", text="Qty")
        tree.heading("price", text="Price")
        tree.heading("total", text="Total")
        tree.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        for name, qty, price in items:
            tree.insert("", tk.END, values=(qty, f"{price:.2f}", f"{qty*price:.2f}"), text=name)
        # actions
        frame = ttk.Frame(w)
        frame.pack(fill=tk.X, padx=6, pady=(0,6))
        ttk.Button(frame, text="Print Receipt (Text)", command=lambda oid=order_id: self.print_order_receipt(oid)).pack(side=tk.LEFT, padx=4)
        if REPORTLAB_AVAILABLE:
            ttk.Button(frame, text="Generate PDF Receipt", command=lambda oid=order_id: self.generate_pdf_and_open(oid)).pack(side=tk.LEFT, padx=4)
        ttk.Button(frame, text="Mark as Ready", command=lambda oid=order_id: self.mark_order_status_and_refresh(oid, 'ready')).pack(side=tk.RIGHT, padx=4)
        ttk.Button(frame, text="Mark as Served", command=lambda oid=order_id: self.mark_order_status_and_refresh(oid, 'served')).pack(side=tk.RIGHT, padx=4)

    def print_order_receipt(self, order_id):
        try:
            path = make_text_receipt(order_id)
            print_receipt_textfile(path)
            messagebox.showinfo("Print", f"Receipt created: {path} (sent to printer if supported).")
        except Exception as e:
            messagebox.showerror("Error", f"Could not print receipt: {e}")

    def generate_pdf_and_open(self, order_id):
        try:
            out = make_pdf_receipt(order_id)
            # open file
            if os.name == 'nt':
                os.startfile(out)
            else:
                if os.uname().sysname == "Darwin":
                    os.system(f"open '{out}'")
                else:
                    os.system(f"xdg-open '{out}' &")
            messagebox.showinfo("PDF", f"PDF receipt generated: {out}")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def mark_order_status_and_refresh(self, order_id, status):
        update_order_status(order_id, status)
        self.load_table_orders()
        self.refresh_kitchen()
        messagebox.showinfo("Updated", f"Order {order_id} marked {status}.")

    def mark_selected_order_paid(self):
        sel = self.table_orders_tree.selection()
        if not sel:
            messagebox.showwarning("Select", "Select an order to mark paid.")
            return
        oid = int(sel[0])
        update_order_status(oid, 'paid')
        self.load_table_orders()
        self.refresh_kitchen()
        messagebox.showinfo("Paid", f"Order {oid} marked as paid.")

    # ----------------------
    # Table management actions
    # ----------------------
    def add_new_table(self):
        name = simpledialog.askstring("New Table", "Enter table name (e.g., Table 11):", parent=self.root)
        if not name:
            return
        conn = get_connection()
        c = conn.cursor()
        try:
            c.execute("INSERT INTO tables (name) VALUES (?)", (name,))
            conn.commit()
            messagebox.showinfo("Table Added", f"Table '{name}' added.")
            self.tables = fetch_tables()
            self.tables_listbox.insert(tk.END, f"{name} (ID:{c.lastrowid})")
        except sqlite3.IntegrityError:
            messagebox.showerror("Error", "Table name must be unique.")
        finally:
            conn.close()

    def close_selected_table(self):
        sel = self.tables_listbox.curselection()
        if not sel:
            messagebox.showwarning("Select", "Select a table to close.")
            return
        idx = sel[0]
        tid, tname = self.tables[idx]
        # check unpaid orders
        orders = fetch_orders_for_table(tid)
        unpaid = [o for o in orders if o[1] != 'paid']
        if unpaid:
            if not messagebox.askyesno("Unpaid Orders", f"There are {len(unpaid)} unpaid orders. Do you want to mark them paid and close?"):
                return
            for o in unpaid:
                update_order_status(o[0], 'paid')
        messagebox.showinfo("Closed", f"Table '{tname}' closed (orders marked paid if any).")
        self.load_table_orders()

    # ----------------------
    # Menu editor (simple)
    # ----------------------
    def add_edit_menu_item(self):
        # simple form to add a menu item
        def save_item():
            n = name_var.get().strip()
            try:
                p = float(price_var.get())
            except Exception:
                messagebox.showerror("Invalid", "Price must be a number.")
                return
            cat = cat_var.get().strip()
            conn = get_connection()
            c = conn.cursor()
            c.execute("INSERT INTO menu_items (name, price, category) VALUES (?, ?, ?)", (n, p, cat))
            conn.commit()
            conn.close()
            self.menu_items = fetch_menu_items()
            self.populate_menu_tree()
            top.destroy()
            messagebox.showinfo("Saved", "Menu item added.")

        top = tk.Toplevel(self.root)
        top.title("Add Menu Item")
        ttk.Label(top, text="Name").grid(row=0, column=0, sticky=tk.W, padx=6, pady=6)
        name_var = tk.StringVar()
        ttk.Entry(top, textvariable=name_var, width=40).grid(row=0, column=1, padx=6, pady=6)
        ttk.Label(top, text="Price").grid(row=1, column=0, sticky=tk.W, padx=6, pady=6)
        price_var = tk.StringVar()
        ttk.Entry(top, textvariable=price_var, width=20).grid(row=1, column=1, padx=6, pady=6, sticky=tk.W)
        ttk.Label(top, text="Category").grid(row=2, column=0, sticky=tk.W, padx=6, pady=6)
        cat_var = tk.StringVar()
        ttk.Entry(top, textvariable=cat_var, width=30).grid(row=2, column=1, padx=6, pady=6, sticky=tk.W)
        ttk.Button(top, text="Save", command=save_item).grid(row=3, column=0, columnspan=2, pady=10)

    # ----------------------
    # Kitchen screen
    # ----------------------
    def open_kitchen_screen(self):
        if self.kitchen_window and tk.Toplevel.winfo_exists(self.kitchen_window):
            try:
                self.kitchen_window.lift()
                return
            except Exception:
                pass
        self.kitchen_window = tk.Toplevel(self.root)
        self.kitchen_window.title("Kitchen Screen - Pending Orders")
        self.kitchen_window.geometry("600x500")
        frame = ttk.Frame(self.kitchen_window, padding=8)
        frame.pack(fill=tk.BOTH, expand=True)
        self.kitchen_tree = ttk.Treeview(frame, columns=("table","status","created","total"), show='headings')
        self.kitchen_tree.heading("table", text="Table")
        self.kitchen_tree.heading("status", text="Status")
        self.kitchen_tree.heading("created", text="Created")
        self.kitchen_tree.heading("total", text="Total")
        self.kitchen_tree.pack(fill=tk.BOTH, expand=True)
        bframe = ttk.Frame(frame)
        bframe.pack(fill=tk.X, pady=6)
        ttk.Button(bframe, text="Refresh", command=self.refresh_kitchen).pack(side=tk.LEFT)
        ttk.Button(bframe, text="Mark Selected Preparing", command=lambda: self.kitchen_mark_selected('preparing')).pack(side=tk.LEFT, padx=4)
        ttk.Button(bframe, text="Mark Selected Ready", command=lambda: self.kitchen_mark_selected('ready')).pack(side=tk.LEFT, padx=4)
        ttk.Button(bframe, text="Mark Selected Served", command=lambda: self.kitchen_mark_selected('served')).pack(side=tk.LEFT, padx=4)
        self.refresh_kitchen()

    def refresh_kitchen(self):
        # ensure kitchen_tree exists and its underlying tk widget is still alive
        kt = getattr(self, 'kitchen_tree', None)
        if not kt:
            return
        try:
            if not kt.winfo_exists():
                return
        except Exception:
            # widget is gone / invalid
            return

        # safe to use kt now
        for r in kt.get_children():
            kt.delete(r)
        rows = fetch_pending_orders_for_kitchen()
        for oid, tname, status, total, created_at in rows:
            created_fmt = created_at.split("T")[0] + " " + created_at.split("T")[1].split(".")[0]
            kt.insert("", tk.END, iid=str(oid), values=(tname, status, created_fmt, f"{total:.2f}"))

    def kitchen_mark_selected(self, status):
        sel = self.kitchen_tree.selection()
        if not sel:
            messagebox.showwarning("Select", "Select an order to update.")
            return
        for s in sel:
            oid = int(s)
            update_order_status(oid, status)
        self.refresh_kitchen()
        self.load_table_orders()
        messagebox.showinfo("Updated", "Order(s) updated.")

    def auto_mark_preparing(self):
        rows = fetch_pending_orders_for_kitchen()
        for oid, tname, status, total, created_at in rows:
            if status == 'placed':
                update_order_status(oid, 'preparing')
        self.refresh_kitchen()
        messagebox.showinfo("Auto", "Old placed orders marked as preparing.")

    # ----------------------
    # Background poll updates (refresh kitchen and tables)
    # ----------------------
    def poll_updates(self):
        import time
        while self.keep_polling:
            try:
                # reload orders for selected table
                if self.selected_table_id:
                    self.root.after(0, self.load_table_orders)
                # refresh kitchen if open
                if getattr(self, 'kitchen_window', None) and tk.Toplevel.winfo_exists(self.kitchen_window):
                    self.root.after(0, self.refresh_kitchen)
            except Exception:
                pass
            time.sleep(5)

    def shutdown(self):
        self.keep_polling = False
        self.root.destroy()

# --------------------------
# Main
# --------------------------
def main():
    init_db()
    root = tk.Tk()
    app = POSApp(root)
    root.protocol("WM_DELETE_WINDOW", app.shutdown)
    root.mainloop()

if __name__ == "__main__":
    main()
