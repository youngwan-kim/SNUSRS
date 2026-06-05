// ============================================================
//  plot_vmmsdat.C
//  ROOT macro for vmm-sdat output analysis
//
//  Usage (from RecoTest directory):
//    root -l -b -q 'plot_vmmsdat.C("file.root")'
//
//  Requires libvmm-sdat.so for the branch dictionaries.
//  Produces: <basename>_plots.pdf
//           <basename>/001_summary_1.pdf  002_hits_adc_tdc_1.pdf  ...
//           <basename>_histos.root  (hits/, clusters_detector/,
//                                    clusters_plane/, builtin/)
//
//  Supports two file types:
//    - Strip-cluster files  : hits + clusters_detector (1D built-in histos)
//    - Plane-cluster files  : hits + clusters_plane + clusters_detector
//                             (2D built-in histos, per-plane info)
// ============================================================

#include <TFile.h>
#include <TTree.h>
#include <TH1D.h>
#include <TH2D.h>
#include <TCanvas.h>
#include <TStyle.h>
#include <TPad.h>
#include <TString.h>
#include <TLatex.h>
#include <TLegend.h>
#include <TNamed.h>
#include <TROOT.h>

void plot_vmmsdat(const char* rootfile = "260526Test_20260526141344.root") {

  // ── Load vmm-sdat dictionary ─────────────────────────────────────────────
  gSystem->Load("/home/snucms/VMMSRS/vmm-sdat/build/libvmm-sdat.so");

  TFile *f = TFile::Open(rootfile);
  if (!f || f->IsZombie()) {
    printf("ERROR: cannot open %s\n", rootfile);
    return;
  }

  // ── Trees ─────────────────────────────────────────────────────────────────
  TTree *thits   = (TTree*)f->Get("hits");
  TTree *tplane  = (TTree*)f->Get("clusters_plane");    // only in plane-cluster files
  TTree *tdet    = (TTree*)f->Get("clusters_detector");

  // Detect plane-cluster files by non-empty clusters_plane tree
  // (some old files may have an empty clusters_plane tree)
  Long64_t n_plane_check = tplane ? tplane->GetEntries() : 0;
  bool is_plane_file = (n_plane_check > 0);

  if (!thits)  { printf("WARNING: hits tree not found\n"); }
  if (!tdet)   { printf("WARNING: clusters_detector tree not found\n"); }
  if (is_plane_file) printf("INFO: plane-cluster file detected\n");

  // ── Built-in histograms (type depends on file kind) ──────────────────────
  // Strip-cluster files have TH1D: 1_cluster, 1_size, 1_charge
  // Plane-cluster files have TH2D: 1_cluster, 1_cluster_utpc, etc.
  TH1D *h1_cluster_1d = nullptr;
  TH1D *h1_size_1d    = nullptr;
  TH1D *h1_charge_1d  = nullptr;

  TH2D *h2_cluster      = nullptr;
  TH2D *h2_cluster_utpc = nullptr;
  TH2D *h2_cluster_c2   = nullptr;
  TH2D *h2_cluster_algo = nullptr;
  TH2D *h2_size_p0      = nullptr;
  TH2D *h2_size_p1      = nullptr;
  TH2D *h2_size_p01     = nullptr;
  TH2D *h2_charge_p0    = nullptr;
  TH2D *h2_charge_p1    = nullptr;
  TH2D *h2_charge_p01   = nullptr;
  TH1D *h1_dt_planes    = nullptr;
  TH1D *h1_dt_utpc      = nullptr;
  TH1D *h1_dt_c2        = nullptr;
  TH1D *h1_dt0          = nullptr;
  TH1D *h1_dt1          = nullptr;

  if (!is_plane_file) {
    h1_cluster_1d = (TH1D*)f->Get("1_cluster");
    h1_size_1d    = (TH1D*)f->Get("1_size");
    h1_charge_1d  = (TH1D*)f->Get("1_charge");
  } else {
    h2_cluster      = (TH2D*)f->Get("1_cluster");
    h2_cluster_utpc = (TH2D*)f->Get("1_cluster_utpc");
    h2_cluster_c2   = (TH2D*)f->Get("1_cluster_charge2");
    h2_cluster_algo = (TH2D*)f->Get("1_cluster_algo");
    h2_size_p0      = (TH2D*)f->Get("1_size_plane0");
    h2_size_p1      = (TH2D*)f->Get("1_size_plane1");
    h2_size_p01     = (TH2D*)f->Get("1_size_plane01");
    h2_charge_p0    = (TH2D*)f->Get("1_charge_plane0");
    h2_charge_p1    = (TH2D*)f->Get("1_charge_plane1");
    h2_charge_p01   = (TH2D*)f->Get("1_charge_plane01");
    h1_dt_planes    = (TH1D*)f->Get("1_delta_time_planes");
    h1_dt_utpc      = (TH1D*)f->Get("1_delta_time_utpc_planes");
    h1_dt_c2        = (TH1D*)f->Get("1_delta_time_charge2_planes");
    h1_dt0          = (TH1D*)f->Get("1_dt0");
    h1_dt1          = (TH1D*)f->Get("1_dt1");
  }

  // Retrieve run metadata ────────────────────────────────────────────────────
  TString run_date  = ""; TString run_date_end = "";
  TString run_dur   = "";
  if (TNamed *t = (TNamed*)f->Get("date"))     run_date    = t->GetTitle();
  if (TNamed *t = (TNamed*)f->Get("date_end")) run_date_end= t->GetTitle();
  if (TNamed *t = (TNamed*)f->Get("duration")) run_dur     = t->GetTitle();

  Long64_t n_hits    = thits  ? thits ->GetEntries() : 0;
  Long64_t n_plane   = tplane ? tplane->GetEntries() : 0;
  Long64_t n_cls     = tdet   ? tdet  ->GetEntries() : 0;
  printf("Hits: %lld   Plane clusters: %lld   Detector clusters: %lld\n",
         n_hits, n_plane, n_cls);
  printf("Run start : %s\n", run_date.Data());
  printf("Run end   : %s\n", run_date_end.Data());
  printf("Duration  : %s s\n", run_dur.Data());

  // ── Style ─────────────────────────────────────────────────────────────────
  gStyle->SetOptStat("eMRuo");   // entries, mean, RMS, under, overflow
  gStyle->SetOptTitle(1);
  gStyle->SetTitleSize(0.05,"t");
  gStyle->SetPalette(kBird);
  gStyle->SetNumberContours(100);

  // ── Output PDF, per-page directory, and histogram ROOT file ──────────────
  TString outbase = TString(rootfile).ReplaceAll(".root","");
  TString outpdf  = outbase + "_plots.pdf";
  TString outdir  = outbase;
  TString outrootname = outbase + "_histos.root";
  gSystem->mkdir(outdir, kTRUE);

  TFile *fout = TFile::Open(outrootname, "RECREATE");
  TDirectory *dHits    = fout->mkdir("hits");
  TDirectory *dDet     = fout->mkdir("clusters_detector");
  TDirectory *dPlane   = fout->mkdir("clusters_plane");
  TDirectory *dBuiltin = fout->mkdir("builtin");

  // Write built-in histograms from the input file into the builtin/ directory
  if (!is_plane_file) {
    if (h1_cluster_1d) dBuiltin->WriteTObject(h1_cluster_1d, "1_cluster");
    if (h1_size_1d)    dBuiltin->WriteTObject(h1_size_1d,    "1_size");
    if (h1_charge_1d)  dBuiltin->WriteTObject(h1_charge_1d,  "1_charge");
  } else {
    if (h2_cluster)      dBuiltin->WriteTObject(h2_cluster,      "1_cluster");
    if (h2_cluster_utpc) dBuiltin->WriteTObject(h2_cluster_utpc, "1_cluster_utpc");
    if (h2_cluster_c2)   dBuiltin->WriteTObject(h2_cluster_c2,   "1_cluster_charge2");
    if (h2_cluster_algo) dBuiltin->WriteTObject(h2_cluster_algo, "1_cluster_algo");
    if (h2_size_p0)      dBuiltin->WriteTObject(h2_size_p0,      "1_size_plane0");
    if (h2_size_p1)      dBuiltin->WriteTObject(h2_size_p1,      "1_size_plane1");
    if (h2_size_p01)     dBuiltin->WriteTObject(h2_size_p01,     "1_size_plane01");
    if (h2_charge_p0)    dBuiltin->WriteTObject(h2_charge_p0,    "1_charge_plane0");
    if (h2_charge_p1)    dBuiltin->WriteTObject(h2_charge_p1,    "1_charge_plane1");
    if (h2_charge_p01)   dBuiltin->WriteTObject(h2_charge_p01,   "1_charge_plane01");
    if (h1_dt_planes)    dBuiltin->WriteTObject(h1_dt_planes,    "1_delta_time_planes");
    if (h1_dt_utpc)      dBuiltin->WriteTObject(h1_dt_utpc,      "1_delta_time_utpc_planes");
    if (h1_dt_c2)        dBuiltin->WriteTObject(h1_dt_c2,        "1_delta_time_charge2_planes");
    if (h1_dt0)          dBuiltin->WriteTObject(h1_dt0,          "1_dt0");
    if (h1_dt1)          dBuiltin->WriteTObject(h1_dt1,          "1_dt1");
  }

  // Restore input file as current directory so TTree::Draw puts histos there
  f->cd();

  TCanvas *c = new TCanvas("c","VMM-SDAT Plots",1400,900);
  c->Print(outpdf + "[");   // open multi-page PDF

  // For each sub-pad with content, clone its primitives onto a fresh single-pad
  // canvas and save it as an individual PDF; also append the full page to the
  // combined multi-page PDF.
  int page_n = 0;
  int plot_n = 0;
  auto SavePage = [&](const char* name) {
    page_n++;
    for (int ip = 1; ; ip++) {
      TVirtualPad *pad = c->GetPad(ip);
      if (!pad) break;
      TList *prims = pad->GetListOfPrimitives();
      if (!prims || prims->GetSize() == 0) continue;
      plot_n++;
      TString fname = TString::Format("%s/%03d_%s_%d.pdf",
                                      outdir.Data(), plot_n, name, ip);
      TCanvas *ctmp = new TCanvas(Form("ctmp%d_%d", page_n, ip), name, 700, 500);
      ctmp->SetLogx(pad->GetLogx());
      ctmp->SetLogy(pad->GetLogy());
      ctmp->SetLogz(pad->GetLogz());
      TObjLink *lnk = prims->FirstLink();
      while (lnk) {
        if (lnk->GetObject())
          lnk->GetObject()->DrawClone(lnk->GetOption());
        lnk = lnk->Next();
      }
      ctmp->Modified(); ctmp->Update();
      ctmp->Print(fname);
      delete ctmp;
    }
    c->cd();        // restore focus to main canvas
    c->Print(outpdf);
  };

  // Helper lambda – draw title page
  auto TitlePage = [&](TString title) {
    c->Clear(); c->Divide(1,1);
    TLatex L;
    L.SetNDC();
    L.SetTextAlign(22);
    L.SetTextSize(0.07);
    L.DrawLatex(0.5, 0.60, title);
    L.SetTextSize(0.035);
    L.SetTextColor(kGray+2);
    L.DrawLatex(0.5, 0.48, TString("File: ") + rootfile);
    L.DrawLatex(0.5, 0.42, TString("Start: ") + run_date);
    L.DrawLatex(0.5, 0.36, TString("End  : ") + run_date_end);
    L.DrawLatex(0.5, 0.30, TString("Duration: ") + run_dur + " s");
    TString statLine;
    if (is_plane_file)
      statLine = TString::Format(
        "Hits: %lld     Plane clusters: %lld     Det clusters: %lld",
        n_hits, n_plane, n_cls);
    else
      statLine = TString::Format(
        "Hits: %lld     Clusters: %lld", n_hits, n_cls);
    L.DrawLatex(0.5, 0.22, statLine);
    SavePage("summary");
  };

  // ============================================================
  //  PAGE 1 – Run summary
  // ============================================================
  TitlePage("VMM-SDAT Run Summary");

  // ============================================================
  //  HITS TREE PLOTS
  // ============================================================
  if (thits) {

    // ── Page 2: ADC and TDC distributions ─────────────────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hadc = new TH1D("hadc","Hit ADC;ADC counts;Hits",1023,0,1023);
    thits->Draw("adc>>hadc","","hist",n_hits);
    hadc->SetLineColor(kBlue+1); hadc->Draw("hist");
    dHits->WriteTObject(hadc);

    c->cd(2);
    TH1D *htdc = new TH1D("htdc","Hit TDC;TDC counts;Hits",64,0,64);
    thits->Draw("tdc>>htdc","","hist",n_hits);
    htdc->SetLineColor(kRed+1); htdc->Draw("hist");
    dHits->WriteTObject(htdc);

    c->cd(3);
    TH1D *hbcid = new TH1D("hbcid","Hit BCID;BCID;Hits",4096,0,4096);
    thits->Draw("bcid>>hbcid","","hist",n_hits);
    hbcid->SetLineColor(kGreen+2); hbcid->Draw("hist");
    dHits->WriteTObject(hbcid);

    c->cd(4);
    TH1D *hchip = new TH1D("hchip","Chip Time;Chip time (ns);Hits",200,-50,150);
    thits->Draw("chip_time>>hchip","","hist",n_hits);
    hchip->SetLineColor(kMagenta+1); hchip->Draw("hist");
    dHits->WriteTObject(hchip);

    SavePage("hits_adc_tdc");

    // ── Page 3: Strip (position) occupancy ────────────────────────────────
    c->Clear(); c->Divide(1,2);

    c->cd(1);
    TH1D *hpos = new TH1D("hpos","Strip Occupancy (all hits);Strip (pos);Hits",
                           512,0,512);
    thits->Draw("pos>>hpos","","hist",n_hits);
    hpos->SetLineColor(kBlue+2); hpos->Draw("hist");
    dHits->WriteTObject(hpos);

    c->cd(2);
    TH2D *hpos_adc = new TH2D("hpos_adc","ADC vs Strip;Strip (pos);ADC counts",
                               512,0,512, 256,0,1024);
    thits->Draw("adc:pos>>hpos_adc","","colz",n_hits);
    hpos_adc->Draw("colz");
    dHits->WriteTObject(hpos_adc);

    SavePage("hits_strip_occupancy");

    // ── Page 4: Per-VMM occupancy ─────────────────────────────────────────
    c->Clear(); c->Divide(1,2);

    c->cd(1);
    TH1D *hvmm = new TH1D("hvmm","VMM Occupancy;VMM number;Hits",
                           16,0,16);
    thits->Draw("vmm>>hvmm","","hist",n_hits);
    hvmm->SetLineColor(kOrange+2); hvmm->Draw("hist");
    dHits->WriteTObject(hvmm);

    c->cd(2);
    TH2D *hvmm_ch = new TH2D("hvmm_ch","VMM vs Channel;Channel (0-63);VMM number",
                              64,0,64, 16,0,16);
    thits->Draw("vmm:ch>>hvmm_ch","","colz",n_hits);
    hvmm_ch->Draw("colz");
    dHits->WriteTObject(hvmm_ch);

    SavePage("hits_vmm_occupancy");

    // ── Page 5: Hit time vs position (rate map) ───────────────────────────
    c->Clear(); c->Divide(1,2);

    c->cd(1);
    TH1D *hrate = new TH1D("hrate",
        "Hit rate vs time;Readout time (#mus);Hits / bin",
        1000, 0, 0);
    thits->Draw("readout_time/1e3>>hrate","","hist",n_hits);
    hrate->SetLineColor(kBlue+1); hrate->Draw("hist");
    dHits->WriteTObject(hrate);

    c->cd(2);
    TH2D *htime_pos = new TH2D("htime_pos",
        "Time vs Strip;Strip;Time (ns)",
        512,0,512, 100,0,0);
    thits->Draw("time:pos>>htime_pos","","colz",500000); // limit for speed
    htime_pos->Draw("colz");
    dHits->WriteTObject(htime_pos);

    SavePage("hits_rate_time");

    // ── Detect which VMMs are present in the data ─────────────────────────
    std::vector<int> vmm_list;
    {
      TH1D *hvmm_scan = new TH1D("hvmm_scan","",16,0,16);
      thits->Draw("vmm>>hvmm_scan","","goff",n_hits);
      for (int iv = 0; iv < 16; iv++)
        if (hvmm_scan->GetBinContent(iv+1) > 0) vmm_list.push_back(iv);
      delete hvmm_scan;
    }
    int n_vmms = (int)vmm_list.size();
    printf("VMMs found (%d): ", n_vmms);
    for (int v : vmm_list) printf("%d ", v); printf("\n");

    // Choose a compact grid: up to 4 columns, as many rows as needed
    int ncols = (n_vmms <= 4) ? n_vmms : 4;
    int nrows = (n_vmms + ncols - 1) / ncols;

    // ── Page 6: ADC per VMM (panel plot) ─────────────────────────────────
    c->Clear(); c->Divide(ncols, nrows);

    for (int i = 0; i < n_vmms; i++) {
      c->cd(i+1);
      int vmm_id = vmm_list[i];
      TH1D *hv = new TH1D(Form("hv%d",vmm_id),
          Form("VMM %d ADC;ADC;Hits",vmm_id),
          128,0,1024);
      TString cut = TString::Format("vmm==%d",vmm_id);
      thits->Draw(Form("adc>>hv%d",vmm_id), cut, "hist", n_hits);
      hv->SetLineColor(kBlue+1); hv->Draw("hist");
      dHits->WriteTObject(hv);
    }
    SavePage("hits_adc_per_vmm");

    // ── Page 7: Channel occupancy per VMM (panel plot) ────────────────────
    c->Clear(); c->Divide(ncols, nrows);

    for (int i = 0; i < n_vmms; i++) {
      c->cd(i+1);
      int vmm_id = vmm_list[i];
      TH1D *hch = new TH1D(Form("hch%d",vmm_id),
          Form("VMM %d channel occ.;Channel;Hits",vmm_id),
          64,0,64);
      TString cut = TString::Format("vmm==%d",vmm_id);
      thits->Draw(Form("ch>>hch%d",vmm_id), cut, "hist", n_hits);
      hch->SetLineColor(kRed+1); hch->Draw("hist");
      dHits->WriteTObject(hch);
    }
    SavePage("hits_ch_per_vmm");

  } // end hits plots

  // ============================================================
  //  CLUSTERS DETECTOR PLOTS
  // ============================================================
  if (tdet) {

    // ── Page 8: Cluster position distributions ────────────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hcpos = new TH1D("hcpos",
        "Cluster position (centroid);Strip (pos0);Clusters",
        512,0,512);
    tdet->Draw("pos0>>hcpos","","hist",n_cls);
    hcpos->SetLineColor(kBlue+2); hcpos->Draw("hist");
    dDet->WriteTObject(hcpos);

    c->cd(2);
    TH1D *hcpos_u = new TH1D("hcpos_u",
        "Cluster position (#muTPC);Strip (pos0_utpc);Clusters",
        512,0,512);
    tdet->Draw("pos0_utpc>>hcpos_u","","hist",n_cls);
    hcpos_u->SetLineColor(kRed+2); hcpos_u->Draw("hist");
    dDet->WriteTObject(hcpos_u);

    c->cd(3);
    TH1D *hcpos_c = new TH1D("hcpos_c",
        "Cluster position (charge2);Strip (pos0_charge2);Clusters",
        512,0,512);
    tdet->Draw("pos0_charge2>>hcpos_c","","hist",n_cls);
    hcpos_c->SetLineColor(kGreen+3); hcpos_c->Draw("hist");
    dDet->WriteTObject(hcpos_c);

    c->cd(4);
    TH1D *hcpos_a = new TH1D("hcpos_a",
        "Cluster position (algo);Strip (pos0_algo);Clusters",
        512,0,512);
    tdet->Draw("pos0_algo>>hcpos_a","","hist",n_cls);
    hcpos_a->SetLineColor(kMagenta+2); hcpos_a->Draw("hist");
    dDet->WriteTObject(hcpos_a);

    SavePage("cls_positions");

    // ── Page 9: Cluster ADC and size ──────────────────────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hcadc = new TH1D("hcadc","Cluster ADC sum;ADC sum;Clusters",
                            512,0,16384);
    tdet->Draw("adc0>>hcadc","","hist",n_cls);
    hcadc->SetLineColor(kBlue+2); hcadc->Draw("hist");
    dDet->WriteTObject(hcadc);

    c->cd(2);
    TH1D *hcsz = new TH1D("hcsz","Cluster Size;Strips;Clusters",
                           20,0,20);
    tdet->Draw("size0>>hcsz","","hist",n_cls);
    hcsz->SetLineColor(kRed+2); hcsz->Draw("hist");
    dDet->WriteTObject(hcsz);

    c->cd(3);
    TH2D *hadc_sz = new TH2D("hadc_sz",
        "ADC vs Cluster size;Cluster size;ADC sum",
        20,0,20, 256,0,16384);
    tdet->Draw("adc0:size0>>hadc_sz","","colz",n_cls);
    hadc_sz->Draw("colz");
    dDet->WriteTObject(hadc_sz);

    c->cd(4);
    TH2D *hsz_pos = new TH2D("hsz_pos",
        "Cluster size vs position;Strip;Cluster size",
        512,0,512, 20,0,20);
    tdet->Draw("size0:pos0>>hsz_pos","","colz",n_cls);
    hsz_pos->Draw("colz");
    dDet->WriteTObject(hsz_pos);

    SavePage("cls_adc_size");

    // ── Page 10: Cluster time and dt0 ─────────────────────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hctime = new TH1D("hctime",
        "Cluster time (centroid);Time (ns);Clusters",
        1000,0,0);
    tdet->Draw("time0>>hctime","","hist",n_cls);
    hctime->SetLineColor(kBlue+2); hctime->Draw("hist");
    dDet->WriteTObject(hctime);

    c->cd(2);
    TH1D *hdt0 = new TH1D("hdt0",
        "dt0 (time since last cluster);dt0 (ns);Clusters",
        1100,-1000,109000);
    tdet->Draw("dt0>>hdt0","","hist",n_cls);
    hdt0->SetLineColor(kRed+2); hdt0->Draw("hist");
    dDet->WriteTObject(hdt0);

    c->cd(3);
    // dt0 zoomed in (0..5000 ns) — shows inter-cluster timing structure
    TH1D *hdt0z = new TH1D("hdt0z",
        "dt0 zoomed (0-5000 ns);dt0 (ns);Clusters",
        500,0,5000);
    tdet->Draw("dt0>>hdt0z","dt0>=0&&dt0<5000","hist",n_cls);
    hdt0z->SetLineColor(kRed+3); hdt0z->Draw("hist");
    dDet->WriteTObject(hdt0z);

    c->cd(4);
    TH1D *hspan = new TH1D("hspan",
        "Cluster time span;span_cluster0 (ns);Clusters",
        200,0,1000);
    tdet->Draw("span_cluster0>>hspan","","hist",n_cls);
    hspan->SetLineColor(kGreen+2); hspan->Draw("hist");
    dDet->WriteTObject(hspan);

    SavePage("cls_time_dt0");

    // ── Page 11: Cluster ADC vs position + built-in histos ───────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH2D *hadc_pos = new TH2D("hadc_pos",
        "ADC vs Strip;Strip;ADC sum",
        512,0,512, 256,0,16384);
    tdet->Draw("adc0:pos0>>hadc_pos","","colz",n_cls);
    hadc_pos->Draw("colz");
    dDet->WriteTObject(hadc_pos);

    if (!is_plane_file) {
      // Strip-cluster files: TH1D built-in histos
      c->cd(2);
      if (h1_cluster_1d) {
        h1_cluster_1d->SetLineColor(kBlue+2);
        h1_cluster_1d->SetTitle("Cluster occupancy (built-in);Strip;Clusters");
        h1_cluster_1d->Draw("hist");
      }
      c->cd(3);
      if (h1_size_1d) {
        h1_size_1d->SetLineColor(kRed+2);
        h1_size_1d->SetTitle("Avg cluster size per strip (built-in);Strip;Avg size");
        h1_size_1d->Draw("hist");
      }
      c->cd(4);
      if (h1_charge_1d) {
        h1_charge_1d->SetLineColor(kGreen+3);
        h1_charge_1d->SetTitle("Avg cluster charge per strip (built-in);Strip;Avg ADC");
        h1_charge_1d->Draw("hist");
      }
    } else {
      // Plane-cluster files: 2D position from detector clusters
      c->cd(2);
      TH1D *hcpos1 = new TH1D("hcpos1",
          "Cluster position plane 1;Strip (pos1);Clusters",
          512,0,512);
      tdet->Draw("pos1>>hcpos1","","hist",n_cls);
      hcpos1->SetLineColor(kRed+2); hcpos1->Draw("hist");
      dDet->WriteTObject(hcpos1);

      c->cd(3);
      TH2D *hxy = new TH2D("hxy",
          "2D hit map (centroid);X plane (pos0);Y plane (pos1)",
          256,0,256, 256,0,256);
      tdet->Draw("pos1:pos0>>hxy","","colz",n_cls);
      hxy->Draw("colz");
      dDet->WriteTObject(hxy);

      c->cd(4);
      TH2D *hxy_u = new TH2D("hxy_u",
          "2D hit map (#muTPC);X plane (pos0_utpc);Y plane (pos1_utpc)",
          256,0,256, 256,0,256);
      tdet->Draw("pos1_utpc:pos0_utpc>>hxy_u","","colz",n_cls);
      hxy_u->Draw("colz");
      dDet->WriteTObject(hxy_u);
    }

    SavePage("cls_adc_vs_pos");

    // ── Page 12: max_delta_time and max_missing_strip ─────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hmdt = new TH1D("hmdt",
        "Max #Deltat within cluster;max_delta_time0 (ns);Clusters",
        300,0,300);
    tdet->Draw("max_delta_time0>>hmdt","","hist",n_cls);
    hmdt->SetLineColor(kOrange+2); hmdt->Draw("hist");
    dDet->WriteTObject(hmdt);

    c->cd(2);
    TH1D *hmms = new TH1D("hmms",
        "Max missing strip;max_missing_strip0;Clusters",
        20,0,20);
    tdet->Draw("max_missing_strip0>>hmms","","hist",n_cls);
    hmms->SetLineColor(kCyan+2); hmms->Draw("hist");
    dDet->WriteTObject(hmms);

    c->cd(3);
    TH2D *hmdt_sz = new TH2D("hmdt_sz",
        "Max #Deltat vs size;Cluster size;Max #Deltat (ns)",
        20,0,20, 300,0,300);
    tdet->Draw("max_delta_time0:size0>>hmdt_sz","","colz",n_cls);
    hmdt_sz->Draw("colz");
    dDet->WriteTObject(hmdt_sz);

    c->cd(4);
    TH2D *hmdt_adc = new TH2D("hmdt_adc",
        "Max #Deltat vs ADC;ADC sum;Max #Deltat (ns)",
        256,0,16384, 300,0,300);
    tdet->Draw("max_delta_time0:adc0>>hmdt_adc","","colz",n_cls);
    hmdt_adc->Draw("colz");
    dDet->WriteTObject(hmdt_adc);

    SavePage("cls_delta_time");

    // ── Page 13: Cluster time vs strip position (timing map) ─────────────
    c->Clear(); c->Divide(1,2);

    c->cd(1);
    TH1D *hcrate = new TH1D("hcrate",
        "Cluster rate vs time;Time (ms);Clusters / bin",
        1000,0,0);
    tdet->Draw("time0/1e6>>hcrate","","hist",n_cls);
    hcrate->SetLineColor(kBlue+2); hcrate->Draw("hist");
    dDet->WriteTObject(hcrate);

    c->cd(2);
    TH2D *htime_strip = new TH2D("htime_strip",
        "Cluster time vs strip;Strip;Time (ms)",
        512,0,512, 200,0,0);
    tdet->Draw("time0/1e6:pos0>>htime_strip","","colz",500000); // sample
    htime_strip->Draw("colz");
    dDet->WriteTObject(htime_strip);

    SavePage("cls_rate_time");

    // ── Page 14: Position method comparison ──────────────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hdiff_uc = new TH1D("hdiff_uc",
        "pos0 - pos0_utpc;#Deltastrip;Clusters",
        200,-10,10);
    tdet->Draw("pos0-pos0_utpc>>hdiff_uc","","hist",n_cls);
    hdiff_uc->SetLineColor(kBlue+2); hdiff_uc->Draw("hist");
    dDet->WriteTObject(hdiff_uc);

    c->cd(2);
    TH1D *hdiff_cc = new TH1D("hdiff_cc",
        "pos0 - pos0_charge2;#Deltastrip;Clusters",
        200,-10,10);
    tdet->Draw("pos0-pos0_charge2>>hdiff_cc","","hist",n_cls);
    hdiff_cc->SetLineColor(kRed+2); hdiff_cc->Draw("hist");
    dDet->WriteTObject(hdiff_cc);

    c->cd(3);
    TH1D *hdiff_ac = new TH1D("hdiff_ac",
        "pos0 - pos0_algo;#Deltastrip;Clusters",
        200,-10,10);
    tdet->Draw("pos0-pos0_algo>>hdiff_ac","","hist",n_cls);
    hdiff_ac->SetLineColor(kGreen+3); hdiff_ac->Draw("hist");
    dDet->WriteTObject(hdiff_ac);

    c->cd(4);
    // Overlay all position methods on same canvas
    TH1D *hov_c  = new TH1D("hov_c","",512,0,512);
    TH1D *hov_u  = new TH1D("hov_u","",512,0,512);
    TH1D *hov_q  = new TH1D("hov_q","",512,0,512);
    TH1D *hov_a  = new TH1D("hov_a","",512,0,512);
    tdet->Draw("pos0>>hov_c","","goff",n_cls);
    tdet->Draw("pos0_utpc>>hov_u","","goff",n_cls);
    tdet->Draw("pos0_charge2>>hov_q","","goff",n_cls);
    tdet->Draw("pos0_algo>>hov_a","","goff",n_cls);
    hov_c->SetTitle("Position methods overlay;Strip;Clusters");
    hov_c->SetLineColor(kBlue+2);  hov_c->Draw("hist");
    hov_u->SetLineColor(kRed+2);   hov_u->Draw("histsame");
    hov_q->SetLineColor(kGreen+3); hov_q->Draw("histsame");
    hov_a->SetLineColor(kMagenta+2); hov_a->Draw("histsame");
    dDet->WriteTObject(hov_c);
    dDet->WriteTObject(hov_u);
    dDet->WriteTObject(hov_q);
    dDet->WriteTObject(hov_a);

    TLegend *leg = new TLegend(0.6,0.6,0.9,0.88);
    leg->AddEntry(hov_c,"centroid","l");
    leg->AddEntry(hov_u,"#muTPC","l");
    leg->AddEntry(hov_q,"charge2","l");
    leg->AddEntry(hov_a,"algo","l");
    leg->Draw();

    SavePage("cls_position_methods");

  } // end cluster detector plots

  // ============================================================
  //  PLANE CLUSTER PLOTS  (only for plane-cluster files)
  // ============================================================
  if (is_plane_file && tplane) {

    // Split entries by plane
    Long64_t n_p0 = 0, n_p1 = 0;
    {
      TH1D *htmp = new TH1D("htmp_plane","",4,0,4);
      tplane->Draw("plane>>htmp_plane","","goff",n_plane);
      n_p0 = (Long64_t)htmp->GetBinContent(1); // plane==0
      n_p1 = (Long64_t)htmp->GetBinContent(2); // plane==1
      delete htmp;
    }
    printf("Plane 0 clusters: %lld   Plane 1 clusters: %lld\n", n_p0, n_p1);

    // ── Page PA: Plane clusters – position, ADC, size overview ───────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hpp0 = new TH1D("hpp0","",256,0,256);
    TH1D *hpp1 = new TH1D("hpp1","",256,0,256);
    tplane->Draw("pos>>hpp0","plane==0","goff",n_plane);
    tplane->Draw("pos>>hpp1","plane==1","goff",n_plane);
    hpp0->SetTitle("Plane cluster position;Strip (pos);Clusters");
    hpp0->SetLineColor(kBlue+2);  hpp0->Draw("hist");
    hpp1->SetLineColor(kRed+2);   hpp1->Draw("histsame");
    dPlane->WriteTObject(hpp0, "pos_plane0");
    dPlane->WriteTObject(hpp1, "pos_plane1");
    {
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hpp0,"Plane 0","l");
      lg->AddEntry(hpp1,"Plane 1","l");
      lg->Draw();
    }

    c->cd(2);
    TH1D *hpa0 = new TH1D("hpa0","",128,0,4096);
    TH1D *hpa1 = new TH1D("hpa1","",128,0,4096);
    tplane->Draw("adc>>hpa0","plane==0","goff",n_plane);
    tplane->Draw("adc>>hpa1","plane==1","goff",n_plane);
    hpa0->SetTitle("Plane cluster ADC;ADC sum;Clusters");
    hpa0->SetLineColor(kBlue+2); hpa0->Draw("hist");
    hpa1->SetLineColor(kRed+2);  hpa1->Draw("histsame");
    dPlane->WriteTObject(hpa0, "adc_plane0");
    dPlane->WriteTObject(hpa1, "adc_plane1");
    {
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hpa0,"Plane 0","l");
      lg->AddEntry(hpa1,"Plane 1","l");
      lg->Draw();
    }

    c->cd(3);
    TH1D *hps0 = new TH1D("hps0","",20,0,20);
    TH1D *hps1 = new TH1D("hps1","",20,0,20);
    tplane->Draw("size>>hps0","plane==0","goff",n_plane);
    tplane->Draw("size>>hps1","plane==1","goff",n_plane);
    hps0->SetTitle("Plane cluster size;Strips;Clusters");
    hps0->SetLineColor(kBlue+2); hps0->Draw("hist");
    hps1->SetLineColor(kRed+2);  hps1->Draw("histsame");
    dPlane->WriteTObject(hps0, "size_plane0");
    dPlane->WriteTObject(hps1, "size_plane1");
    {
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hps0,"Plane 0","l");
      lg->AddEntry(hps1,"Plane 1","l");
      lg->Draw();
    }

    c->cd(4);
    TH1D *hcoinc0 = new TH1D("hcoinc0","",2,0,2);
    TH1D *hcoinc1 = new TH1D("hcoinc1","",2,0,2);
    tplane->Draw("plane_coincidence>>hcoinc0","plane==0","goff",n_plane);
    tplane->Draw("plane_coincidence>>hcoinc1","plane==1","goff",n_plane);
    hcoinc0->SetTitle("Plane coincidence flag;0=no coincidence, 1=coincident;Clusters");
    hcoinc0->GetXaxis()->SetBinLabel(1,"No coincidence");
    hcoinc0->GetXaxis()->SetBinLabel(2,"Coincident");
    hcoinc0->SetLineColor(kBlue+2); hcoinc0->Draw("hist");
    hcoinc1->SetLineColor(kRed+2);  hcoinc1->Draw("histsame");
    dPlane->WriteTObject(hcoinc0, "coincidence_plane0");
    dPlane->WriteTObject(hcoinc1, "coincidence_plane1");
    {
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hcoinc0,"Plane 0","l");
      lg->AddEntry(hcoinc1,"Plane 1","l");
      lg->Draw();
    }

    SavePage("plane_cls_overview");

    // ── Page PB: Plane cluster 2D maps (ADC vs pos, size vs pos) ─────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH2D *hap0 = new TH2D("hap0",
        "Plane 0: ADC vs position;Strip (pos);ADC sum",
        256,0,256, 128,0,4096);
    tplane->Draw("adc:pos>>hap0","plane==0","colz",n_plane);
    hap0->Draw("colz");
    dPlane->WriteTObject(hap0, "adc_vs_pos_plane0");

    c->cd(2);
    TH2D *hap1 = new TH2D("hap1",
        "Plane 1: ADC vs position;Strip (pos);ADC sum",
        256,0,256, 128,0,4096);
    tplane->Draw("adc:pos>>hap1","plane==1","colz",n_plane);
    hap1->Draw("colz");
    dPlane->WriteTObject(hap1, "adc_vs_pos_plane1");

    c->cd(3);
    TH2D *hsp0 = new TH2D("hsp0",
        "Plane 0: size vs position;Strip (pos);Cluster size",
        256,0,256, 20,0,20);
    tplane->Draw("size:pos>>hsp0","plane==0","colz",n_plane);
    hsp0->Draw("colz");
    dPlane->WriteTObject(hsp0, "size_vs_pos_plane0");

    c->cd(4);
    TH2D *hsp1 = new TH2D("hsp1",
        "Plane 1: size vs position;Strip (pos);Cluster size",
        256,0,256, 20,0,20);
    tplane->Draw("size:pos>>hsp1","plane==1","colz",n_plane);
    hsp1->Draw("colz");
    dPlane->WriteTObject(hsp1, "size_vs_pos_plane1");

    SavePage("plane_cls_2d_maps");

    // ── Page PC: Plane cluster timing ──────────────────────────────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    TH1D *hmdt0 = new TH1D("hmdt0","",300,0,300);
    TH1D *hmdt1 = new TH1D("hmdt1","",300,0,300);
    tplane->Draw("max_delta_time>>hmdt0","plane==0","goff",n_plane);
    tplane->Draw("max_delta_time>>hmdt1","plane==1","goff",n_plane);
    hmdt0->SetTitle("Max #Deltat within cluster;max_delta_time (ns);Clusters");
    hmdt0->SetLineColor(kBlue+2); hmdt0->Draw("hist");
    hmdt1->SetLineColor(kRed+2);  hmdt1->Draw("histsame");
    dPlane->WriteTObject(hmdt0, "max_delta_time_plane0");
    dPlane->WriteTObject(hmdt1, "max_delta_time_plane1");
    {
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hmdt0,"Plane 0","l");
      lg->AddEntry(hmdt1,"Plane 1","l");
      lg->Draw();
    }

    c->cd(2);
    TH1D *hsc0 = new TH1D("hsc0","",200,0,1000);
    TH1D *hsc1 = new TH1D("hsc1","",200,0,1000);
    tplane->Draw("span_cluster>>hsc0","plane==0","goff",n_plane);
    tplane->Draw("span_cluster>>hsc1","plane==1","goff",n_plane);
    hsc0->SetTitle("Cluster time span;span_cluster (ns);Clusters");
    hsc0->SetLineColor(kBlue+2); hsc0->Draw("hist");
    hsc1->SetLineColor(kRed+2);  hsc1->Draw("histsame");
    dPlane->WriteTObject(hsc0, "span_cluster_plane0");
    dPlane->WriteTObject(hsc1, "span_cluster_plane1");
    {
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hsc0,"Plane 0","l");
      lg->AddEntry(hsc1,"Plane 1","l");
      lg->Draw();
    }

    c->cd(3);
    TH2D *hmdtp0 = new TH2D("hmdtp0",
        "Plane 0: max #Deltat vs pos;Strip (pos);Max #Deltat (ns)",
        256,0,256, 300,0,300);
    tplane->Draw("max_delta_time:pos>>hmdtp0","plane==0","colz",n_plane);
    hmdtp0->Draw("colz");
    dPlane->WriteTObject(hmdtp0, "max_delta_time_vs_pos_plane0");

    c->cd(4);
    TH2D *hmdtp1 = new TH2D("hmdtp1",
        "Plane 1: max #Deltat vs pos;Strip (pos);Max #Deltat (ns)",
        256,0,256, 300,0,300);
    tplane->Draw("max_delta_time:pos>>hmdtp1","plane==1","colz",n_plane);
    hmdtp1->Draw("colz");
    dPlane->WriteTObject(hmdtp1, "max_delta_time_vs_pos_plane1");

    SavePage("plane_cls_timing");

    // ── Page PD: Detector clusters – 2D X-Y hit maps (all 4 methods) ─────
    if (tdet && n_cls > 0) {
      c->Clear(); c->Divide(2,2);

      c->cd(1);
      TH2D *hxy_c = new TH2D("hxy_c",
          "X-Y hit map (centroid);X plane (pos0);Y plane (pos1)",
          256,0,256, 256,0,256);
      tdet->Draw("pos1:pos0>>hxy_c","","colz",n_cls);
      hxy_c->Draw("colz");
      dDet->WriteTObject(hxy_c);

      c->cd(2);
      TH2D *hxy_u2 = new TH2D("hxy_u2",
          "X-Y hit map (#muTPC);X plane (pos0_utpc);Y plane (pos1_utpc)",
          256,0,256, 256,0,256);
      tdet->Draw("pos1_utpc:pos0_utpc>>hxy_u2","","colz",n_cls);
      hxy_u2->Draw("colz");
      dDet->WriteTObject(hxy_u2);

      c->cd(3);
      TH2D *hxy_c2 = new TH2D("hxy_c2",
          "X-Y hit map (charge2);X plane (pos0_charge2);Y plane (pos1_charge2)",
          256,0,256, 256,0,256);
      tdet->Draw("pos1_charge2:pos0_charge2>>hxy_c2","","colz",n_cls);
      hxy_c2->Draw("colz");
      dDet->WriteTObject(hxy_c2);

      c->cd(4);
      TH2D *hxy_a = new TH2D("hxy_a",
          "X-Y hit map (algo);X plane (pos0_algo);Y plane (pos1_algo)",
          256,0,256, 256,0,256);
      tdet->Draw("pos1_algo:pos0_algo>>hxy_a","","colz",n_cls);
      hxy_a->Draw("colz");
      dDet->WriteTObject(hxy_a);

      SavePage("det_cls_xy_maps");

      // ── Page PE: Detector clusters – inter-plane timing ─────────────────
      c->Clear(); c->Divide(2,2);

      c->cd(1);
      TH1D *hdp01 = new TH1D("hdp01",
          "Inter-plane #Deltat (centroid);delta_plane_0_1 (ns);Clusters",
          200,-500,500);
      tdet->Draw("delta_plane_0_1>>hdp01","","hist",n_cls);
      hdp01->SetLineColor(kBlue+2); hdp01->Draw("hist");
      dDet->WriteTObject(hdp01);

      c->cd(2);
      TH1D *hdt0_ = new TH1D("hdt0_",
          "dt per plane;dt (ns);Clusters",
          1100,-1000,109000);
      TH1D *hdt1_ = new TH1D("hdt1_","",1100,-1000,109000);
      tdet->Draw("dt0>>hdt0_","","goff",n_cls);
      tdet->Draw("dt1>>hdt1_","","goff",n_cls);
      hdt0_->SetLineColor(kBlue+2); hdt0_->Draw("hist");
      hdt1_->SetLineColor(kRed+2);  hdt1_->Draw("histsame");
      dDet->WriteTObject(hdt0_, "dt0_plane0");
      dDet->WriteTObject(hdt1_, "dt1_plane1");
      {
        TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
        lg->AddEntry(hdt0_,"dt0 (plane 0)","l");
        lg->AddEntry(hdt1_,"dt1 (plane 1)","l");
        lg->Draw();
      }

      c->cd(3);
      TH2D *hadc01 = new TH2D("hadc01",
          "ADC plane 1 vs plane 0;ADC plane 0;ADC plane 1",
          128,0,4096, 128,0,4096);
      tdet->Draw("adc1:adc0>>hadc01","","colz",n_cls);
      hadc01->Draw("colz");
      dDet->WriteTObject(hadc01);

      c->cd(4);
      TH2D *hsz01 = new TH2D("hsz01",
          "Size plane 1 vs plane 0;Size plane 0;Size plane 1",
          20,0,20, 20,0,20);
      tdet->Draw("size1:size0>>hsz01","","colz",n_cls);
      hsz01->Draw("colz");
      dDet->WriteTObject(hsz01);

      SavePage("det_cls_interplane");
    }

    // ── Page PF: Built-in 2D histograms – X-Y cluster maps ───────────────
    c->Clear(); c->Divide(2,2);

    c->cd(1);
    if (h2_cluster) {
      h2_cluster->SetTitle("X-Y cluster map (centroid, built-in);X strip;Y strip");
      h2_cluster->Draw("colz");
    }
    c->cd(2);
    if (h2_cluster_utpc) {
      h2_cluster_utpc->SetTitle("X-Y cluster map (#muTPC, built-in);X strip;Y strip");
      h2_cluster_utpc->Draw("colz");
    }
    c->cd(3);
    if (h2_cluster_c2) {
      h2_cluster_c2->SetTitle("X-Y cluster map (charge2, built-in);X strip;Y strip");
      h2_cluster_c2->Draw("colz");
    }
    c->cd(4);
    if (h2_cluster_algo) {
      h2_cluster_algo->SetTitle("X-Y cluster map (algo, built-in);X strip;Y strip");
      h2_cluster_algo->Draw("colz");
    }
    SavePage("builtin_xy_histos");

    // ── Page PG: Built-in size and charge plane maps ──────────────────────
    c->Clear(); c->Divide(2,3);

    c->cd(1);
    if (h2_size_p0) {
      h2_size_p0->SetTitle("Avg cluster size plane 0 (built-in);X strip;Y strip");
      h2_size_p0->Draw("colz");
    }
    c->cd(2);
    if (h2_charge_p0) {
      h2_charge_p0->SetTitle("Avg cluster charge plane 0 (built-in);X strip;Y strip");
      h2_charge_p0->Draw("colz");
    }
    c->cd(3);
    if (h2_size_p1) {
      h2_size_p1->SetTitle("Avg cluster size plane 1 (built-in);X strip;Y strip");
      h2_size_p1->Draw("colz");
    }
    c->cd(4);
    if (h2_charge_p1) {
      h2_charge_p1->SetTitle("Avg cluster charge plane 1 (built-in);X strip;Y strip");
      h2_charge_p1->Draw("colz");
    }
    c->cd(5);
    if (h2_size_p01) {
      h2_size_p01->SetTitle("Avg cluster size plane 0+1 (built-in);X strip;Y strip");
      h2_size_p01->Draw("colz");
    }
    c->cd(6);
    if (h2_charge_p01) {
      h2_charge_p01->SetTitle("Avg cluster charge plane 0+1 (built-in);X strip;Y strip");
      h2_charge_p01->Draw("colz");
    }
    SavePage("builtin_size_charge");

    // ── Page PH: Built-in delta_time and dt histograms ───────────────────
    c->Clear(); c->Divide(2,3);

    c->cd(1);
    if (h1_dt_planes) {
      h1_dt_planes->SetLineColor(kBlue+2);
      h1_dt_planes->SetTitle("Inter-plane #Deltat (centroid, built-in);#Deltat (ns);Entries");
      h1_dt_planes->Draw("hist");
    }
    c->cd(2);
    if (h1_dt_utpc) {
      h1_dt_utpc->SetLineColor(kRed+2);
      h1_dt_utpc->SetTitle("Inter-plane #Deltat (#muTPC, built-in);#Deltat (ns);Entries");
      h1_dt_utpc->Draw("hist");
    }
    c->cd(3);
    if (h1_dt_c2) {
      h1_dt_c2->SetLineColor(kGreen+3);
      h1_dt_c2->SetTitle("Inter-plane #Deltat (charge2, built-in);#Deltat (ns);Entries");
      h1_dt_c2->Draw("hist");
    }
    c->cd(4);
    if (h1_dt0) {
      h1_dt0->SetLineColor(kBlue+2);
      h1_dt0->SetTitle("dt plane 0 (built-in);dt (ns);Entries");
      h1_dt0->Draw("hist");
    }
    c->cd(5);
    if (h1_dt1) {
      h1_dt1->SetLineColor(kRed+2);
      h1_dt1->SetTitle("dt plane 1 (built-in);dt (ns);Entries");
      h1_dt1->Draw("hist");
    }
    // Overlay dt0 and dt1
    c->cd(6);
    if (h1_dt0 && h1_dt1) {
      TH1D *hdt0c = (TH1D*)h1_dt0->Clone("hdt0c");
      TH1D *hdt1c = (TH1D*)h1_dt1->Clone("hdt1c");
      hdt0c->SetTitle("dt overlay planes 0 & 1;dt (ns);Entries");
      hdt0c->SetLineColor(kBlue+2); hdt0c->Draw("hist");
      hdt1c->SetLineColor(kRed+2);  hdt1c->Draw("histsame");
      TLegend *lg = new TLegend(0.62,0.70,0.88,0.88);
      lg->AddEntry(hdt0c,"dt plane 0","l");
      lg->AddEntry(hdt1c,"dt plane 1","l");
      lg->Draw();
    }
    SavePage("builtin_dt_histos");

  } // end plane cluster plots

  // ── Close PDF ─────────────────────────────────────────────────────────────
  c->Print(outpdf + "]");
  printf("\nSaved: %s\n", outpdf.Data());
  printf("Individual plot PDFs: %s/  (%d plots)\n", outdir.Data(), plot_n);

  // ── Close histogram ROOT file ─────────────────────────────────────────────
  fout->Write("", TObject::kOverwrite);
  fout->Close();
  printf("Histograms ROOT file: %s\n", outrootname.Data());

  f->Close();
}
