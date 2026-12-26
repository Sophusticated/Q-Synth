#! /usr/bin/env python3

# Irfansha Shaik, Aarhus, 26 December 2023.

# Optimize a cnot circuit by synthesis:
# - input: an input cnot circuit
# - goal: transform stabilizer X matric to goal matrix by CNOT operations
# - output: minimal number of gates (other metrics are a todo)

import os
import time
import qsynth.CnotPlusT.cnot_synthesis as cs
from qiskit import QuantumCircuit
from qiskit.quantum_info import Clifford
from qsynth.CnotPlusT.run_planner import RunPlanner as rp
from qsynth.LayoutSynthesis.circuit_utils import gate_get_qubit
from qsynth.CliffordSynthesis.circuit_utils import (
    extract_circuit,
    get_measured_circuit,
    compute_and_print_costs,
)
from qsynth.CnotPlusT.generate_pddl_specification import (
    generate_problem_specification,
    get_goal_matrix_and_phase_polynomial_from_cnot_rz_circuit,
)
from qsynth.CnotPlusT.options import Options as op
from qsynth.Utilities.result import MappingResult


# Applies a phase of k*(pi/4) on qubit q, using the lowest T-cost: Z/S cover the
# even part of k, and at most one T for the odd part.
# We never emit Tdg, so odd K is a T gate.
def add_phase(circ, q, k):
    k %= 8
    if k & 4:
        circ.z(q)
    if k & 2:
        circ.s(q)
    if k & 1:
        circ.t(q)


# Turns a plan into a circuit. Local to CnotPlusT since lifted.pddl's action set is not clifford.
# A "t p_name" action means parity p_name's phase has been resolved on this qubit.
# A "cs/csdg/cz qa qb a b c" action means a,b,c  are all resolved
def extract_circuit(plan, t, options, num_qubits, parity_ks):
    opt_circuit = QuantumCircuit(num_qubits)
    for k in range(0, t):
        cur_action = plan[k]
        qubit1 = int(cur_action[1][1:])
        if cur_action[0] == "cnot":
            qubit2 = int(cur_action[2][1:])
            opt_circuit.cx(qubit1, qubit2)
        elif cur_action[0] == "t":
            p_name = cur_action[2]
            add_phase(opt_circuit, qubit1, parity_ks[p_name])
        elif cur_action[0] in ("cs", "csdg", "cz", "fold"):
            qubit2 = int(cur_action[2][1:])
            a_name, b_name, c_name = cur_action[3], cur_action[4], cur_action[5]
            k_a, k_b, k_c = parity_ks[a_name], parity_ks[b_name], parity_ks[c_name]
            add_phase(opt_circuit, qubit1, k_a + k_c)
            add_phase(opt_circuit, qubit2, k_b + k_c)
            if cur_action[0] == "cs":
                opt_circuit.cs(qubit1, qubit2)
            elif cur_action[0] == "csdg":
                opt_circuit.csdg(qubit1, qubit2)
            elif cur_action[0] == "cz":
                opt_circuit.cz(qubit1, qubit2)
            # "fold", no 2-qubit gate needed
        else:
            raise ValueError(f"Unsupported action in plan: {cur_action[0]}")
    return opt_circuit, {}

# solve using a planner:
def solve_cnot_synth(goal_matrix, phase_polynomial, options, num_qubits):
    pddl_lines, parity_ks = generate_problem_specification(
        goal_matrix, phase_polynomial, options, num_qubits
    )
    print(pddl_lines)
    # writing pddl to file:
    print(options.pddl_problem_out)
    f = open(options.pddl_problem_out, "w")
    for line in pddl_lines:
        f.write(line)
    f.close()
    run_instance = rp(options)
    # returning empty plan:
    return run_instance.plan, parity_ks


# Solve cnot_synth problem with a planner, and print the result
def cnot_synth_main(goal_matrix, phase_polynomial, options, num_qubits):
    start_time = time.perf_counter()
    if options.verbose > 1:
        print(f"\nUsing {options.encoding} encoding,", end=" ")
    if options.verbose > 1:
        print(f"\nUsing Planner {options.planner}")
    if options.verbose > 1 and options.coupling_graph:
        print(f"Mapping to Coupling graph:\n {options.coupling_graph}\n")
    plan, parity_ks = solve_cnot_synth(goal_matrix, phase_polynomial, options, num_qubits)
    if plan == None:
        # empty:
        return None, None, None
    plan_length = len(plan)
    opt_circuit, qubit_map = extract_circuit(plan, plan_length, options, num_qubits, parity_ks)
    # print(f"\nSolved in {plan_length} steps")
    total_time = time.perf_counter() - start_time
    if options.verbose > 1:
        print(f"\nTime taken: {total_time}")
    return plan_length, opt_circuit, qubit_map


def set_options(
    encoding,
    planner,
    time,
    minimization,
    verbose,
    coupling_graph,
    cnot_cost=1,
    cs_cost=2,
    csdg_cost=2,
    cz_cost=0,
    enable_gadgets=True,
):
    options = op()
    options.verbose = verbose
    options.encoding = encoding
    options.planner = planner
    options.time = time
    options.coupling_graph = coupling_graph
    options.minimization = minimization
    options.qubit_permute = False
    options.cnot_cost = cnot_cost
    options.cs_cost = cs_cost
    options.csdg_cost = csdg_cost
    options.cz_cost = cz_cost
    options.enable_gadgets = enable_gadgets

    # find Benchmarks and Domains,
    source_location = os.path.dirname(cs.__file__)
    options.domains = os.path.join(source_location, "Domains")

    aux_files = "intermediate_files"

    if options.coupling_graph:
        # We only handle right now with plain lifted encoding:
        # TODO: handle for rest of the encoding with permutations and swaps:
        assert options.encoding == "lifted" or options.encoding == "lifted-swaps"
        map_string = "-map"
    else:
        map_string = ""

    # we use intermediate directory for intermediate files:
    os.makedirs(aux_files, exist_ok=True)
    options.pddl_domain_out = os.path.join(
        options.domains, options.encoding + map_string + ".pddl"
    )
    options.pddl_problem_out = os.path.join(aux_files, "problem.pddl")
    options.log_out = os.path.join(aux_files, "log_out")
    options.SAS_file = os.path.join(aux_files, "out.sas")
    options.plan_file = os.path.join(aux_files, "plan")
    return options


def equivalence_check(org_circuit, opt_circuit, qubit_map, options):
    if options.verbose > 1:
        print("================== Checking Equivalence ==================")
    if (
        "permute" in options.encoding
        or "swaps" in options.encoding
        or (options.qubit_permute and qubit_map != None)
    ):
        # Measuring original circuit:
        org_circuit_copy = org_circuit.copy()
        org_circuit_copy.measure_all()
        if options.verbose > 1:
            print(org_circuit_copy)
        measured_circuit = get_measured_circuit(opt_circuit, qubit_map)
        if options.verbose > 1:
            print(measured_circuit)
        # checking equivalence:
        if options.verbose > 0:
            print(
                "Currently, equivalence checking with permutations/swaps is not supported"
            )
    else:
        org_clifford_matrix = Clifford(org_circuit)
        opt_circuit_clifford = Clifford(opt_circuit)
        assert org_clifford_matrix == opt_circuit_clifford
        # print(opt_circuit)
        if options.verbose > 1:
            print("Optimized circuit is equivalent to the original circuit")


# given a circuit and a coupling map we check if cnot gates satisfy
# the coupling connections:
def coupling_graph_check(circuit, coupling_map):
    if coupling_map:
        for gate in circuit:
            if len(gate.qubits) == 2:
                q1 = gate_get_qubit(gate, 0)
                q2 = gate_get_qubit(gate, 1)
                if [q1, q2] not in coupling_map:
                    return False
    return True


# Returns a more optimal circuit if found or returns the original circuit:
def cnot_optimization(
    circuit,
    encoding="lifted",
    planner="lama",
    time=1800,
    minimization="cnot",
    verbose=None,
    coupling_graph=None,
    cnot_cost=1,
    cs_cost=2,
    csdg_cost=2,
    cz_cost=0,
    enable_gadgets=True,
):
    options = set_options(
        encoding, planner, time, minimization, verbose, coupling_graph,
        cnot_cost, cs_cost, csdg_cost, cz_cost, enable_gadgets,
    )
    #We track the linear matrix and the phase polynomial separately (instead of Clifford as seen in CNOT):
    goal_matrix, phase_polynomial = get_goal_matrix_and_phase_polynomial_from_cnot_rz_circuit(
        circuit
    )
    num_qubits = len(circuit.qubits)

    _, opt_circuit, _ = cnot_synth_main(
        goal_matrix, phase_polynomial, options, num_qubits
    )

    if opt_circuit is None:
        return MappingResult(circuit=circuit, no_plan_found=True)

    # if opt circuit in not None, then we compute costs and check equivalence:
    compute_and_print_costs(circuit, opt_circuit, verbose=verbose)
    # equivalence_check(circuit, opt_circuit, qubit_map, options)
    mapped_result = MappingResult(circuit=opt_circuit)

    return mapped_result


# Optimize cnot circuit given a qasm file:
# Returns a more optimal circuit if found or returns the original circuit:
def cnot_optimization_from_file(
    circuit_in,
    encoding="lifted",
    planner="lama",
    time=1800,
    minimization="cnot",
    verbose=None,
    coupling_graph=None,
    cnot_cost=1,
    cs_cost=2,
    csdg_cost=2,
    cz_cost=0,
    enable_gadgets=True,
):
    circuit = QuantumCircuit.from_qasm_file(circuit_in)
    if not coupling_graph_check(circuit, coupling_graph):
        print("Circuit CNOT gates don't satisfy the coupling graph restrictions")
        exit(-1)
    return cnot_optimization(
        circuit, encoding, planner, time, minimization, verbose, coupling_graph,
        cnot_cost, cs_cost, csdg_cost, cz_cost, enable_gadgets,
    )

'''
Notes:
I now store the phase so I can apply the right number of T gates
I do not do T dagger gates, even though it could easily be implemented

I checked performance when putting a cost on T gates.
around 0.3 for 0 cost
around 0.7 for 1 cost
around 2.2 for 2 cost
around 4.5 for 3 cost 
(lmao)


If we wantto be able to replace Rz gates by  Cz gates or Cs gates
then we need to think about the cost, and in fnoisy QC, the T gates are modelled as free
but in fault tolerant computing the T gates are the expensive ones.
So how should I model cost?
Can I do an example Cs gate replacement
I need to store more information than just the parities
also the parities that are a + b could also be just 1 qubit actually.




'''