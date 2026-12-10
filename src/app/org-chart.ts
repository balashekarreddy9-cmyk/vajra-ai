import { CommonModule } from '@angular/common';
import { Component, Input } from '@angular/core';

export interface OrgChartAgent {
  name: string;
  role: string;
  initials: string;
  avatarClass: string;
  accent: string;
  accentRgb: string;
}

@Component({
  selector: 'app-org-chart',
  imports: [CommonModule],
  templateUrl: './org-chart.html',
  styleUrl: './org-chart.css',
})
export class OrgChartComponent {
  @Input() agents: OrgChartAgent[] = [];

  isOpen = false;

  open(): void {
    this.isOpen = true;
  }

  close(): void {
    this.isOpen = false;
  }
}
