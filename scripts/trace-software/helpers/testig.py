import tkinter as tk
from tkinter import filedialog, messagebox
import os


def select_folder():
    # Open a dialog to select a folder
    folder_path = filedialog.askdirectory()

    # If a folder is selected
    if folder_path:
        folder_label.config(text=f"Selected Folder: {folder_path}")
        load_files(folder_path)


def load_files(folder_path):
    try:
        # List all files in the selected folder
        files = os.listdir(folder_path)
        files_listbox.delete(0, tk.END)  # Clear the listbox
        for file in files:
            files_listbox.insert(tk.END, file)
    except Exception as e:
        messagebox.showerror("Error", f"Failed to load files: {e}")


# Set up the main application window
root = tk.Tk()
root.title("Folder Selector")

# Create and place widgets
select_button = tk.Button(root, text="Select Folder", command=select_folder)
select_button.pack(pady=10)

folder_label = tk.Label(root, text="No folder selected")
folder_label.pack(pady=5)

files_listbox = tk.Listbox(root, width=50, height=15)
files_listbox.pack(pady=10)

# Run the application
root.mainloop()
