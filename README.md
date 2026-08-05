draft readme 

1. setup hardware (check gas inflow,HV / SRS and hybrid connection)
2. check SRS ethernet settings
3. start vmmsc (aliased in DAQ pc) - check pedestals, s-curves (set thresholds for each channels)
4. if 3 is ok, start ACQ (ACQ on button in vmmsc)
5. use tcpdump to save packet as pcapng files
6. use vmm-sdat/build/convertFile ( ./converFile -f filename.pcapng -geo ../run/GEMTest.json -save [[1],[0,1],[1]] -bc 44.444 )
7. use RecoTest/plot_vmmsdat.C macro ( root -l -b -q 'plot_vmmsdat.C("file.root")' )

for live monitoring you could use vmm-web monitoring utlity to check if the stream is valid
