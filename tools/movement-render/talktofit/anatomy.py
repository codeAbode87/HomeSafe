"""Split TalktoFit's surface regions into HomeSafe's labelled muscle heads."""
import numpy as np
from scipy.sparse import csr_matrix

# Prime movers / synergists. Names and roles checked against Movement.work by the host tests.
LEGS = 'VASTUS_LATERALIS VASTUS_MEDIALIS GLUTEUS_MAXIMUS / RECTUS_FEMORIS ADDUCTOR_MAGNUS'
PULL = 'LATISSIMUS_DORSI TERES_MAJOR / DELTOID_POSTERIOR TRAPEZIUS_MIDDLE TRAPEZIUS_LOWER BICEPS_LONG BICEPS_SHORT BRACHIORADIALIS'
ROLES = {
    'squat': LEGS + ' SOLEUS',
    'lunge': LEGS + ' SOLEUS',
    'leg_press': LEGS,
    'leg_extension': 'RECTUS_FEMORIS VASTUS_LATERALIS VASTUS_MEDIALIS /',
    'leg_curl': 'BICEPS_FEMORIS_LONG SEMITENDINOSUS SEMIMEMBRANOSUS BICEPS_FEMORIS_SHORT / GASTROCNEMIUS_LATERAL GASTROCNEMIUS_MEDIAL',
    'calf_raise': 'GASTROCNEMIUS_LATERAL GASTROCNEMIUS_MEDIAL SOLEUS / PERONEUS_LONGUS',
    'hip_hinge': 'GLUTEUS_MAXIMUS BICEPS_FEMORIS_LONG SEMITENDINOSUS SEMIMEMBRANOSUS / ERECTOR_SPINAE ADDUCTOR_MAGNUS',
    'hip_abduction': 'GLUTEUS_MEDIUS / TENSOR_FASCIAE_LATAE GLUTEUS_MAXIMUS',
    'hip_adduction': 'ADDUCTOR_LONGUS ADDUCTOR_MAGNUS GRACILIS /',
    'bench_press': 'PECTORALIS_STERNAL / PECTORALIS_CLAVICULAR DELTOID_ANTERIOR TRICEPS_LATERAL TRICEPS_LONG',
    'incline_press': 'PECTORALIS_CLAVICULAR DELTOID_ANTERIOR / PECTORALIS_STERNAL TRICEPS_LATERAL TRICEPS_LONG',
    'chest_fly': 'PECTORALIS_STERNAL PECTORALIS_CLAVICULAR / DELTOID_ANTERIOR',
    'dip': 'TRICEPS_LATERAL TRICEPS_LONG TRICEPS_MEDIAL PECTORALIS_STERNAL / DELTOID_ANTERIOR',
    'overhead_press': 'DELTOID_ANTERIOR DELTOID_LATERAL / TRICEPS_LONG TRICEPS_LATERAL TRAPEZIUS_UPPER',
    'lateral_raise': 'DELTOID_LATERAL / DELTOID_ANTERIOR TRAPEZIUS_UPPER',
    'front_raise': 'DELTOID_ANTERIOR / DELTOID_LATERAL PECTORALIS_CLAVICULAR TRAPEZIUS_UPPER',
    'rear_delt_fly': 'DELTOID_POSTERIOR / TRAPEZIUS_MIDDLE INFRASPINATUS TRAPEZIUS_LOWER',
    'shrug': 'TRAPEZIUS_UPPER / TRAPEZIUS_MIDDLE',
    'lat_pulldown': PULL,
    'pull_up': PULL,
    'seated_row': 'LATISSIMUS_DORSI TRAPEZIUS_MIDDLE / TERES_MAJOR DELTOID_POSTERIOR TRAPEZIUS_LOWER BICEPS_LONG BICEPS_SHORT',
    'biceps_curl': 'BICEPS_LONG BICEPS_SHORT / BRACHIALIS BRACHIORADIALIS',
    'triceps_pushdown': 'TRICEPS_LATERAL TRICEPS_MEDIAL / TRICEPS_LONG',
    'crunch': 'RECTUS_ABDOMINIS / EXTERNAL_OBLIQUE',
}


def fields(rig, lift):
    from muscles import areas
    region = areas(rig)
    x, y, z = (rig.rest[rig.tri].mean(1) / rig.h).T
    u = abs(x)
    # Distance outward from the midline of each thigh, calf and upper arm.
    female = rig.sex == 'female'
    thigh = u - (.055 if female else .063)
    arm = u - ((.081 + (.795 - y) * .34) if female else (.106 + (.782 - y) * .40))
    calf = u - (.064 if female else .072)
    head = {
        'RECTUS_FEMORIS': region['Quads'] & (abs(thigh) < .014),
        'VASTUS_MEDIALIS': region['Quads'] & (thigh <= -.014),
        'VASTUS_LATERALIS': region['Quads'] & (thigh >= .014),
        'GLUTEUS_MEDIUS': region['Abductors'] & (z < .005),
        'TENSOR_FASCIAE_LATAE': region['Abductors'] & (z >= .005),
        'GLUTEUS_MAXIMUS': region['Glutes'],
        'GRACILIS': region['Adductors'] & (y < .405),
        'ADDUCTOR_LONGUS': region['Adductors'] & (z >= 0),
        'ADDUCTOR_MAGNUS': region['Adductors'],
        'BICEPS_FEMORIS_SHORT': region['Hamstrings'] & (thigh > .008) & (y < .365),
        'BICEPS_FEMORIS_LONG': region['Hamstrings'] & (thigh > 0),
        'SEMITENDINOSUS': region['Hamstrings'] & (thigh > -.016),
        'SEMIMEMBRANOSUS': region['Hamstrings'],
        'PERONEUS_LONGUS': region['Calves'] & (calf > .018) & (z > -.02),
        'SOLEUS': region['Calves'] & (y < .19),
        'GASTROCNEMIUS_LATERAL': region['Calves'] & (calf > 0),
        'GASTROCNEMIUS_MEDIAL': region['Calves'],
        'PECTORALIS_CLAVICULAR': region['Chest'] & (y > .765 - .10 * u),
        'PECTORALIS_STERNAL': region['Chest'],
        'DELTOID_ANTERIOR': region['Front Delts'],
        'DELTOID_LATERAL': region['Side Delts'],
        'DELTOID_POSTERIOR': region['Rear Delts'],
        'TRAPEZIUS_UPPER': region['Traps'],
        'TRAPEZIUS_MIDDLE': region['Upper Back'] & (y > .733),
        'TRAPEZIUS_LOWER': region['Upper Back'],
        'INFRASPINATUS': region['Lats'] & (y > .726),
        'TERES_MAJOR': region['Lats'] & (y > .72) & (u > .059),
        'LATISSIMUS_DORSI': region['Lats'],
        'ERECTOR_SPINAE': region['Lower Back'],
        'BRACHIALIS': region['Biceps'] & (arm > .012) & (y < .69),
        'BICEPS_LONG': region['Biceps'] & (arm > 0),
        'BICEPS_SHORT': region['Biceps'],
        'BRACHIORADIALIS': region['Forearms'] & (z > -.038),
        'TRICEPS_MEDIAL': region['Triceps'] & (y < .67),
        'TRICEPS_LATERAL': region['Triceps'] & (arm > .002),
        'TRICEPS_LONG': region['Triceps'],
        'RECTUS_ABDOMINIS': region['Core'],
        'EXTERNAL_OBLIQUE': region['Obliques'],
    }
    prime, helpers = (part.split() for part in ROLES[lift].split('/'))
    # A triangle belongs to one head only. Smooth across shared skin vertices before
    # splitting UV seams, so the border follows the body even when limbs touch.
    labels = []
    ids = np.zeros(len(x), int)
    for name, mask in head.items():
        if name not in prime + helpers:
            continue
        for side, visible in [('r', x < 0), ('l', x >= 0)]:
            if lift == 'lunge' and side == 'r':
                continue  # The fixed front leg is +X in this split squat.
            labels.append(dict(head=name, role='prime' if name in prime else 'synergist', side=side))
            ids[mask & visible & (ids == 0)] = len(labels)

    count = len(rig.rest)
    indices = rig.tri.ravel()
    incidence = csr_matrix((np.ones(len(indices)), (indices, np.arange(len(indices)) // 3)),
                           shape=(count, len(ids)))
    mean = incidence.multiply(1 / np.maximum(incidence.sum(1), 1))
    weights = mean @ np.eye(len(labels) + 1)[ids, 1:]
    for _ in range(3):
        weights = mean @ (incidence.T @ weights) / 3
    roles = np.array([[a['role'] == role for role in ('prime', 'synergist')] for a in labels])
    strongest = np.where(weights.max(1) > .38, weights.argmax(1) + 1, 0)
    return np.column_stack((weights @ roles, strongest)), labels
