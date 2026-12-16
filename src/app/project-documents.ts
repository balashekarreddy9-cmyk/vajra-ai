import { CommonModule } from '@angular/common';
import { Component, ElementRef, HostListener, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { apiFetch } from './api';
import { trapDialogFocus } from './dialog-focus';

type DocumentSource = 'library' | 'folder';

interface ProjectDocument {
  id: string;
  source: DocumentSource;
  source_path: string | null;
  title: string;
  content: string;
  updated_at: string;
}

@Component({
  selector: 'app-project-documents',
  imports: [CommonModule, FormsModule],
  templateUrl: './project-documents.html',
  styleUrl: './project-documents.css',
})
export class ProjectDocumentsComponent {
  @ViewChild('folderInput') private folderInput?: ElementRef<HTMLInputElement>;
  @ViewChild('dialog') private dialog?: ElementRef<HTMLElement>;

  isOpen = false;
  documents: ProjectDocument[] = [];
  selectedDocumentId: string | null = null;
  selectedSource: DocumentSource = 'library';
  selectedSourcePath: string | null = null;
  documentTitle = '';
  documentContent = '';
  isLoading = true;
  isSaving = false;
  errorMessage = '';
  statusMessage = '';

  constructor() {
    void this.loadDocuments();
  }

  selectDocument(document: ProjectDocument): void {
    this.selectedDocumentId = document.id;
    this.selectedSource = document.source;
    this.selectedSourcePath = document.source_path;
    this.documentTitle = document.title;
    this.documentContent = document.content;
    this.errorMessage = '';
    this.statusMessage = '';
  }

  startNewDocument(): void {
    this.selectedDocumentId = null;
    this.selectedSource = 'library';
    this.selectedSourcePath = null;
    this.documentTitle = '';
    this.documentContent = '';
    this.errorMessage = '';
    this.statusMessage = '';
  }

  chooseFolder(): void {
    this.folderInput?.nativeElement.click();
  }

  async saveDocument(): Promise<void> {
    const title = this.documentTitle.trim();
    if (!title) {
      this.errorMessage = 'Enter a title for this document.';
      return;
    }

    this.isSaving = true;
    this.errorMessage = '';
    this.statusMessage = '';
    try {
      const url = this.selectedDocumentId
        ? `/api/project-documents/${encodeURIComponent(this.selectedDocumentId)}`
        : '/api/project-documents';
      const response = await apiFetch(url, {
        method: this.selectedDocumentId ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title, content: this.documentContent }),
      });
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }

      const saved = (await response.json()) as { id: string };
      await this.loadDocuments();
      const savedDocument = this.documents.find((document) => document.id === saved.id);
      if (savedDocument) {
        this.selectDocument(savedDocument);
      }
      this.statusMessage = 'Document saved to the local project library.';
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'Could not save this document.';
    } finally {
      this.isSaving = false;
    }
  }

  async importFolderDocuments(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    const supportedFiles = files.filter((file) => /\.(md|markdown|txt)$/i.test(file.name));
    const ignoredCount = files.length - supportedFiles.length;
    if (supportedFiles.length === 0) {
      this.errorMessage = 'Choose a folder containing Markdown (.md) or plain-text (.txt) documents.';
      input.value = '';
      return;
    }
    if (supportedFiles.length > 30) {
      this.errorMessage = 'A folder import can contain at most 30 supported documents at a time.';
      input.value = '';
      return;
    }

    this.isSaving = true;
    this.errorMessage = '';
    this.statusMessage = '';
    try {
      const documents = await Promise.all(
        supportedFiles.map(async (file) => ({
          title: file.name,
          source_path: file.webkitRelativePath || file.name,
          content: await file.text(),
        })),
      );
      const response = await apiFetch('/api/project-documents/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ documents }),
      });
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      await this.loadDocuments();
      this.statusMessage =
        `Imported or updated ${supportedFiles.length} document(s).` +
        (ignoredCount ? ` Skipped ${ignoredCount} unsupported file(s).` : '');
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'Could not import this folder.';
    } finally {
      this.isSaving = false;
      input.value = '';
    }
  }

  async deleteSelectedDocument(): Promise<void> {
    if (!this.selectedDocumentId || !window.confirm('Remove this document from the project library?')) {
      return;
    }

    this.isSaving = true;
    this.errorMessage = '';
    this.statusMessage = '';
    try {
      const response = await apiFetch(
        `/api/project-documents/${encodeURIComponent(this.selectedDocumentId)}`,
        { method: 'DELETE' },
      );
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      this.startNewDocument();
      await this.loadDocuments();
      this.statusMessage = 'Document removed from the project library.';
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'Could not remove this document.';
    } finally {
      this.isSaving = false;
    }
  }

  private trigger: HTMLElement | null = null;

  @HostListener('document:keydown', ['$event'])
  handleDialogKeydown(event: KeyboardEvent): void {
    if (!this.isOpen) {
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      this.close();
      return;
    }
    if (event.key === 'Tab') {
      trapDialogFocus(event, this.dialog?.nativeElement);
    }
  }

  close(): void {
    this.isOpen = false;
    this.trigger?.focus();
    this.trigger = null;
  }

  open(): void {
    this.trigger = document.activeElement as HTMLElement | null;
    this.isOpen = true;
    setTimeout(() => this.dialog?.nativeElement.focus());
  }

  async refreshDocuments(): Promise<void> {
    await this.loadDocuments();
  }

  private async loadDocuments(): Promise<void> {
    this.isLoading = true;
    try {
      const response = await apiFetch('/api/project-documents');
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      this.documents = (await response.json()) as ProjectDocument[];
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'Could not load project documents.';
    } finally {
      this.isLoading = false;
    }
  }

  private async readError(response: Response): Promise<string> {
    try {
      const payload = (await response.json()) as { detail?: string };
      return payload.detail ?? `Request failed (${response.status}).`;
    } catch {
      return `Request failed (${response.status}).`;
    }
  }
}
